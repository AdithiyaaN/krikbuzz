import asyncio
import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from datetime import datetime, timezone

import anyio
from fastapi import FastAPI, WebSocket
from fastapi.responses import JSONResponse
from app.core.execution import DatabaseBusy, DatabaseExecution, DatabaseRequestContext
from fastapi.middleware.cors import CORSMiddleware
from fastapi.websockets import WebSocketDisconnect
from sqlalchemy.exc import TimeoutError as SQLAlchemyPoolTimeout

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.database import create_database_engine, create_session_factory
from app.core.logging import configure_logging as configure_json_logging
from app.services.websocket import (
    ConnectionManager,
    NotificationListener,
    Subscription,
    consume_ticket,
    lookup_match,
    replay_events,
    replay_chat_events,
    replay_commentary_events,
    replay_match_state,
)
from app.services.moderation import configured_moderator
from app.services.ai import create_ask_text_provider, create_text_provider

logger = logging.getLogger(__name__)


def configure_logging() -> None:
    configure_json_logging()


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info("Krikbuzz API starting")
        engine = create_database_engine(resolved_settings, application_name="krikbuzz-api")
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.pool_diagnostics = getattr(engine, "_krikbuzz_pool_diagnostics", None)
        limit = min(resolved_settings.database_execution_limit, max(1, resolved_settings.database_pool_size + resolved_settings.database_max_overflow - 1))
        execution = DatabaseExecution(app.state.session_factory, limit, resolved_settings.database_execution_wait_seconds)
        app.state.database = execution
        manager = ConnectionManager(app.state.session_factory, execution=execution)
        listener = NotificationListener(engine, manager) if engine.dialect.name == "postgresql" else None
        app.state.websocket_manager = manager
        app.state.chat_moderator = configured_moderator(
            resolved_settings,
        )
        app.state.text_provider = create_text_provider(resolved_settings)
        app.state.ask_text_provider = create_ask_text_provider(resolved_settings)
        if listener is not None:
            app.state.notification_listener = listener
            listener.start()
        else:
            app.state.notification_listener = None
        try:
            yield
        finally:
            logger.info("Krikbuzz API shutting down")
            await manager.shutdown()
            if listener is not None:
                listener.stop()
            await execution.drain()
            engine.dispose()

    application = FastAPI(
        title=resolved_settings.app_name,
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept"],
    )
    application.add_middleware(DatabaseRequestContext)
    application.state.settings = resolved_settings
    application.include_router(api_router, prefix=resolved_settings.api_prefix)

    @application.exception_handler(DatabaseBusy)
    @application.exception_handler(SQLAlchemyPoolTimeout)
    async def database_busy(request, exc):
        return JSONResponse({"detail": "Database temporarily busy"}, status_code=503, headers={"Retry-After": "1"})

    @application.exception_handler(Exception)
    async def internal_error(request, exc):
        # Starlette's outer ServerErrorMiddleware generates unhandled 500s
        # outside CORSMiddleware. Preserve exact-origin CORS on those responses
        # so browsers can expose the HTTP error instead of masking it as CORS.
        origin = request.headers.get("origin", "").rstrip("/")
        headers = {"Access-Control-Allow-Origin": origin, "Vary": "Origin"} if origin in resolved_settings.allowed_origins else {}
        logger.error("Unhandled API request error", exc_info=(type(exc), exc, exc.__traceback__))
        return JSONResponse({"detail": "Internal server error"}, status_code=500, headers=headers)

    @application.websocket("/ws")
    async def match_feed(websocket: WebSocket) -> None:
        origin = websocket.headers.get("origin")
        allowed_origins = resolved_settings.allowed_origins
        if (resolved_settings.app_env == "production" and origin is None) or (
            origin is not None and origin.rstrip("/") not in allowed_origins
        ):
            await websocket.close(code=4403, reason="Origin not allowed")
            return
        match_identifier = websocket.query_params.get("matchId", "")
        raw_since = websocket.query_params.get("since", "0")
        raw_since_chat = websocket.query_params.get("sinceChatSeq", "0")
        raw_since_commentary = websocket.query_params.get("sinceCommentarySeq", "0")
        ticket_protocol = next(
            (protocol for protocol in websocket.scope.get("subprotocols", []) if protocol.startswith("krikbuzz-ticket.")),
            "",
        )
        ticket = ticket_protocol.removeprefix("krikbuzz-ticket.")
        supported_protocol = "krikbuzz-live-v1" in websocket.scope.get("subprotocols", [])
        try:
            since = int(raw_since)
            since_chat = int(raw_since_chat)
            since_commentary = int(raw_since_commentary)
            if since < 0 or since_chat < 0 or since_commentary < 0 or not match_identifier or not supported_protocol:
                raise ValueError
        except ValueError:
            await websocket.close(code=4400, reason="Invalid matchId or since")
            return

        session_factory = websocket.app.state.session_factory
        execution = websocket.app.state.database

        def authenticate(db):
            user = consume_ticket(db, ticket) if ticket else None
            if user is None:
                return None
            match = lookup_match(db, match_identifier)
            return user.id, user.token_version, match.id if match else None

        try:
            identity = await execution.session(authenticate)
            if identity is None:
                await websocket.close(code=4401, reason="Valid single-use ticket required")
                return
            user_id, token_version, match_id = identity
            if match_id is None:
                await websocket.close(code=4404, reason="Match not found")
                return
        except DatabaseBusy:
            await websocket.close(code=1013, reason="Database busy")
            return
        except SQLAlchemyPoolTimeout:
            logger.warning("WebSocket ticket validation timed out waiting for a database connection")
            await websocket.close(code=1013, reason="Service temporarily busy; reconnect to replay")
            return

        await websocket.accept(subprotocol="krikbuzz-live-v1")
        manager: ConnectionManager = websocket.app.state.websocket_manager
        sub = Subscription(
            websocket=websocket,
            match_id=match_id,
            last_enqueued=since,
            last_chat_enqueued=since_chat,
            last_commentary_enqueued=since_commentary,
            user_id=user_id,
        )
        # Hold the dispatch gate while installing the subscription and taking
        # the persisted snapshot. Notifications arriving in this interval wait,
        # then query from the snapshot's highest sequence.
        await sub.dispatch_lock.acquire()
        registered = await manager.register(
            sub, max_per_user=resolved_settings.max_websocket_connections_per_user
        )
        if not registered:
            sub.dispatch_lock.release()
            try:
                current = await execution.run(_user_token_is_current, session_factory, user_id, token_version)
            except (DatabaseBusy, SQLAlchemyPoolTimeout):
                await websocket.close(code=1013, reason="Database busy")
                return
            await websocket.close(
                code=4429 if current else 4401,
                reason="Connection limit reached" if current else "Authentication revoked",
            )
            return
        replay_gate_held = True
        history: list[dict[str, object]] = []
        match_state_event: dict[str, object] | None = None
        receive_task: asyncio.Task | None = None
        event_task: asyncio.Task | None = None
        try:
            if not await execution.run(_user_token_is_current, session_factory, user_id, token_version):
                await websocket.close(code=4401, reason="Authentication revoked")
                return
            history = await execution.run(replay_events, session_factory, match_id, since)
            chat_history = await execution.run(replay_chat_events, session_factory, match_id, since_chat)
            commentary_history = await execution.run(replay_commentary_events, session_factory, match_id, since_commentary)
            match_state_event = await execution.run(replay_match_state, session_factory, match_id)
            manager.prime_match_state(sub, match_state_event)
            if history:
                sub.last_enqueued = max(sub.last_enqueued, int(history[-1]["seq"]))
            if chat_history:
                sub.last_chat_enqueued = max(sub.last_chat_enqueued, int(chat_history[-1]["chat_seq"]))
            if commentary_history:
                sub.last_commentary_enqueued = max(
                    sub.last_commentary_enqueued, int(commentary_history[-1]["commentary_seq"])
                )
            history.extend(chat_history)
            history.extend(commentary_history)
            last_sent = since
            last_chat_sent = since_chat
            last_commentary_sent = since_commentary
            last_auth_check = asyncio.get_running_loop().time()
            sub.dispatch_lock.release()
            replay_gate_held = False
            for event in history:
                is_chat = event.get("type") == "chat.message"
                is_commentary = event.get("type") == "ai.commentary"
                seq = int(event["chat_seq"] if is_chat else event["commentary_seq"] if is_commentary else event["seq"])
                cursor = last_chat_sent if is_chat else last_commentary_sent if is_commentary else last_sent
                if seq > cursor:
                    await websocket.send_json(event)
                    if is_chat:
                        last_chat_sent = seq
                    elif is_commentary:
                        last_commentary_sent = seq
                    else:
                        last_sent = seq
            if match_state_event is not None:
                await websocket.send_json(match_state_event)
            while True:
                if receive_task is None:
                    receive_task = asyncio.create_task(websocket.receive())
                event_task = asyncio.create_task(sub.queue.get())
                done, pending = await asyncio.wait(
                    {receive_task, event_task}, timeout=20.0, return_when=asyncio.FIRST_COMPLETED
                )
                if not done:
                    event_task.cancel()
                    await asyncio.gather(event_task, return_exceptions=True)
                    event_task = None
                    await websocket.send_json({"type": "heartbeat", "timestamp": datetime.now(timezone.utc).isoformat()})
                elif event_task in done:
                    event = event_task.result()
                    event_type = event.get("type")
                    if event_type == "match.state":
                        await websocket.send_json(event)
                    else:
                        is_chat = event_type == "chat.message"
                        is_commentary = event_type == "ai.commentary"
                        seq = int(event["chat_seq"] if is_chat else event["commentary_seq"] if is_commentary else event["seq"])
                        cursor = last_chat_sent if is_chat else last_commentary_sent if is_commentary else last_sent
                        if seq > cursor:
                            await websocket.send_json(event)
                            if is_chat:
                                last_chat_sent = seq
                            elif is_commentary:
                                last_commentary_sent = seq
                            else:
                                last_sent = seq
                if receive_task in done:
                    received = receive_task.result()
                    receive_task = None
                    if received.get("type") == "websocket.disconnect":
                        break
                for task in pending:
                    if task is not receive_task:
                        task.cancel()
                cancelled_pending = [task for task in pending if task is not receive_task]
                if cancelled_pending:
                    await asyncio.gather(*cancelled_pending, return_exceptions=True)
                event_task = None
                current_loop_time = asyncio.get_running_loop().time()
                if current_loop_time - last_auth_check >= 20.0:
                    if not await execution.run(_user_token_is_current, session_factory, user_id, token_version):
                        await websocket.close(code=4401, reason="Authentication revoked")
                        break
                    last_auth_check = current_loop_time
        except DatabaseBusy:
            await websocket.close(code=1013, reason="Database busy")
        except WebSocketDisconnect:
            pass
        except SQLAlchemyPoolTimeout:
            logger.warning("WebSocket replay timed out waiting for a database connection")
            await websocket.close(code=1013, reason="Service temporarily busy; reconnect to replay")
        except asyncio.CancelledError:
            logger.debug("WebSocket handler cancelled during disconnect or shutdown")
            raise
        finally:
            # Starlette cancels the owning task scope on client disconnect.
            # Shield cleanup so child tasks are cancelled and joined before
            # unregistering the connection even under that cancellation.
            with anyio.CancelScope(shield=True):
                if replay_gate_held:
                    sub.dispatch_lock.release()
                pending_tasks = [task for task in (receive_task, event_task) if task is not None and not task.done()]
                for task in pending_tasks:
                    task.cancel()
                if pending_tasks:
                    await asyncio.gather(*pending_tasks, return_exceptions=True)
                await manager.unregister(sub)

    return application


def _user_token_is_current(session_factory, user_id, token_version: int) -> bool:
    from sqlalchemy import select

    from app.models.user import User

    with session_factory() as db:
        user = db.scalar(select(User).where(User.id == user_id))
        return user is not None and user.is_active and user.token_version == token_version


app = create_app()
