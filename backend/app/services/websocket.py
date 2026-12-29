"""Ticket authentication and PostgreSQL-backed live ball delivery."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import psycopg
from fastapi import WebSocket
from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.exc import TimeoutError as SQLAlchemyPoolTimeout
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, aliased, sessionmaker

from app.models.chat import ChatMessage
from app.models.ai import Commentary
from app.models.match import Ball, Innings, Match, MatchCycle, Team
from app.models.user import User, WebSocketTicket

logger = logging.getLogger(__name__)
NOTIFY_CHANNEL = "krikbuzz_ball_events"
CHAT_NOTIFY_CHANNEL = "krikbuzz_chat_events"
AI_NOTIFY_CHANNEL = "krikbuzz_ai_events"
MATCH_STATE_NOTIFY_CHANNEL = "krikbuzz_match_state_events"
TICKET_LIFETIME_SECONDS = 30
OUTBOUND_QUEUE_SIZE = 64


def issue_ticket(db: Session, user: User) -> dict[str, object]:
    ticket = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    db.execute(
        delete(WebSocketTicket).where(
            or_(WebSocketTicket.expires_at <= now, WebSocketTicket.consumed_at.is_not(None))
        )
    )
    db.add(
        WebSocketTicket(
            token_hash=hashlib.sha256(ticket.encode()).hexdigest(),
            user_id=user.id,
            expires_at=now + timedelta(seconds=TICKET_LIFETIME_SECONDS),
        )
    )
    db.commit()
    return {"ticket": ticket, "expires_in": TICKET_LIFETIME_SECONDS, "token_type": "websocket_ticket"}


def consume_ticket(db: Session, raw_ticket: str) -> User | None:
    now = datetime.now(timezone.utc)
    token_hash = hashlib.sha256(raw_ticket.encode()).hexdigest()
    user_id = db.scalar(
        update(WebSocketTicket)
        .where(
            WebSocketTicket.token_hash == token_hash,
            WebSocketTicket.consumed_at.is_(None),
            WebSocketTicket.expires_at > now,
        )
        .values(consumed_at=now)
        .returning(WebSocketTicket.user_id)
    )
    if user_id is None:
        db.rollback()
        return None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        db.rollback()
        return None
    db.commit()
    return user


def lookup_match(db: Session, identifier: str) -> Match | None:
    try:
        match_uuid = UUID(identifier)
    except ValueError:
        match_uuid = None
    query = select(Match).where(Match.id == match_uuid) if match_uuid else select(Match).where(Match.slug == identifier)
    return db.scalar(query)


def _event_rows(db: Session, match_id: UUID, since: int):
    # Calculate score snapshots over persisted deliveries before applying the
    # replay cursor, so an intermediate replay gets the correct score context.
    cumulative = (
        select(
            Ball,
            func.sum(Ball.total_runs).over(
                partition_by=Ball.innings_id, order_by=Ball.seq, rows=(None, 0)
            ).label("total_score"),
            func.sum(case((Ball.wicket_type.is_not(None), 1), else_=0)).over(
                partition_by=Ball.innings_id, order_by=Ball.seq, rows=(None, 0)
            ).label("wickets"),
            func.sum(case((Ball.is_legal.is_(True), 1), else_=0)).over(
                partition_by=Ball.innings_id, order_by=Ball.seq, rows=(None, 0)
            ).label("legal_balls"),
        )
        .where(Ball.match_id == match_id)
        .subquery()
    )
    ball = aliased(Ball, cumulative)
    return db.execute(
        select(
            ball,
            cumulative.c.total_score,
            cumulative.c.wickets,
            cumulative.c.legal_balls,
            Innings.innings_number,
            Innings.cycle_id,
            MatchCycle.cycle_number,
            Innings.status,
        )
        .join(Innings, Innings.id == ball.innings_id)
        .join(MatchCycle, MatchCycle.id == Innings.cycle_id)
        .where(ball.seq > since)
        .order_by(ball.seq.asc())
    ).all()


def _ball_event(row: Any) -> dict[str, object]:
    ball, score, wickets, legal_balls, innings_number, cycle_id, cycle_number, innings_status = row
    overs = f"{legal_balls // 6}.{legal_balls % 6}"
    run_rate = (float(score) * 6 / legal_balls) if legal_balls else 0.0
    return {
        "type": "ball",
        "match_id": str(ball.match_id),
        "seq": ball.seq,
        "cycle_id": str(cycle_id),
        "cycle_number": cycle_number,
        "innings_id": str(ball.innings_id),
        "innings": innings_number,
        "innings_status": innings_status,
        "over": ball.over_number,
        "ball": ball.ball_number,
        "striker": ball.striker_id,
        "bowler": ball.bowler_id,
        "batter_runs": ball.batter_runs,
        "extras": ball.extras,
        "total_runs": ball.total_runs,
        "wicket": ball.wicket_type is not None,
        "legal_delivery": ball.is_legal,
        "total_score": int(score),
        "wickets": int(wickets),
        "overs": overs,
        "run_rate": round(run_rate, 2),
        "timestamp": ball.occurred_at.isoformat(),
    }


def replay_events(session_factory: sessionmaker[Session], match_id: UUID, since: int) -> list[dict[str, object]]:
    with session_factory() as db:
        return [_ball_event(row) for row in _event_rows(db, match_id, since)]


def replay_match_state(session_factory: sessionmaker[Session], match_id: UUID) -> dict[str, object] | None:
    """Return a durable lifecycle snapshot without introducing a sequence cursor."""
    with session_factory() as db:
        match = db.get(Match, match_id)
        if match is None:
            return None
        innings = db.get(Innings, match.current_innings_id) if match.current_innings_id else None
        cycle = db.get(MatchCycle, innings.cycle_id) if innings is not None else None
        if innings is None or cycle is None:
            return {
                "type": "match.state",
                "match_id": str(match.id),
                "slug": match.slug,
                "status": match.status,
                "cycle": None,
                "current_innings": None,
            }
        batting_team = db.get(Team, innings.batting_team_id)
        bowling_team = db.get(Team, innings.bowling_team_id)
        return {
            "type": "match.state",
            "match_id": str(match.id),
            "slug": match.slug,
            "status": match.status,
            "venue": match.venue,
            "cycle": {
                "id": str(cycle.id),
                "cycle_number": cycle.cycle_number,
                "status": cycle.status,
                "result": cycle.result,
                "started_at": cycle.started_at.isoformat(),
                "completed_at": cycle.completed_at.isoformat() if cycle.completed_at else None,
            },
            "current_innings": {
                "id": str(innings.id),
                "cycle_id": str(innings.cycle_id),
                "innings_number": innings.innings_number,
                "status": innings.status,
                "batting_team": (
                    {"id": str(batting_team.id), "name": batting_team.name, "short_name": batting_team.short_name}
                    if batting_team
                    else None
                ),
                "bowling_team": (
                    {"id": str(bowling_team.id), "name": bowling_team.name, "short_name": bowling_team.short_name}
                    if bowling_team
                    else None
                ),
                "runs": innings.runs,
                "wickets": innings.wickets,
                "legal_balls": innings.legal_balls,
                "overs_limit": innings.overs_limit,
                "target": innings.target,
            },
        }


def _match_state_key(event: dict[str, object] | None) -> tuple[object, ...] | None:
    if event is None:
        return None
    cycle = event.get("cycle")
    innings = event.get("current_innings")
    if not isinstance(cycle, dict) or not isinstance(innings, dict):
        return (event.get("status"), None, None)
    return (
        event.get("status"),
        cycle.get("id"),
        cycle.get("status"),
        cycle.get("result"),
        innings.get("id"),
        innings.get("status"),
        innings.get("target"),
    )


def replay_chat_events(session_factory: sessionmaker[Session], match_id: UUID, since: int, limit: int | None = None) -> list[dict[str, object]]:
    with session_factory() as db:
        query = (
            select(ChatMessage, User.username)
            .join(User, User.id == ChatMessage.user_id)
            .where(ChatMessage.match_id == match_id, ChatMessage.chat_seq > since)
            .order_by(ChatMessage.chat_seq.asc())
        )
        if limit is not None:
            query = query.limit(limit)
        return [
            {
                "type": "chat.message", "match_id": str(message.match_id),
                "chat_seq": message.chat_seq, "message_id": str(message.id),
                "user_id": str(message.user_id), "username": username,
                "content": message.content, "timestamp": message.created_at.isoformat(),
            }
            for message, username in db.execute(query).all()
        ]


def replay_commentary_events(session_factory: sessionmaker[Session], match_id: UUID, since: int) -> list[dict[str, object]]:
    with session_factory() as db:
        rows = db.scalars(
            select(Commentary)
            .where(
                Commentary.match_id == match_id,
                Commentary.generation_status == "completed",
                Commentary.commentary_seq > since,
            )
            .order_by(Commentary.commentary_seq.asc())
        ).all()
        return [
            {
                "type": "ai.commentary",
                "match_id": str(item.match_id),
                "commentary_id": str(item.id),
                "ball_id": str(item.ball_id) if item.ball_id else None,
                "commentary_seq": item.commentary_seq,
                "commentary_type": item.commentary_type,
                "content": item.content,
                "provider": item.provider or "deterministic",
                "model": item.model or "",
                "timestamp": item.updated_at.isoformat(),
            }
            for item in rows
        ]


def replay_match_events(
    session_factory: sessionmaker[Session],
    match_id: UUID,
    since_ball: int,
    since_chat: int,
    since_commentary: int,
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    """Read persisted event streams once for all subscribers of a match."""
    return (
        replay_events(session_factory, match_id, since_ball),
        replay_chat_events(session_factory, match_id, since_chat),
        replay_commentary_events(session_factory, match_id, since_commentary),
    )


@dataclass(eq=False)
class Subscription:
    websocket: WebSocket
    match_id: UUID
    last_enqueued: int
    last_chat_enqueued: int = 0
    last_commentary_enqueued: int = 0
    last_match_state_key: tuple[object, ...] | None = None
    user_id: UUID | None = None
    queue: asyncio.Queue[dict[str, object]] = field(
        default_factory=lambda: asyncio.Queue(maxsize=OUTBOUND_QUEUE_SIZE)
    )
    dispatch_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    closed: bool = False


class ConnectionManager:
    def __init__(self, session_factory: sessionmaker[Session], execution=None):
        self.run_db = execution.run if execution else asyncio.to_thread
        self.session_factory = session_factory
        self.subscriptions: dict[UUID, set[Subscription]] = {}
        self.subscriptions_by_user: dict[UUID, set[Subscription]] = {}
        self.lock = asyncio.Lock()
        self.loop: asyncio.AbstractEventLoop | None = None
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._match_tasks: dict[UUID, asyncio.Task[Any]] = {}
        self._dirty_matches: set[UUID] = set()
        self._shutting_down = False
        self.catch_up_runs = 0
        self.catch_up_queries = 0

    @property
    def active_connections(self) -> int:
        return sum(map(len, self.subscriptions.values()))

    @property
    def active_background_tasks(self) -> int:
        return len(self._background_tasks)

    def _track_task(self, task: asyncio.Task[Any]) -> None:
        self._background_tasks.add(task)

        def finished(done: asyncio.Task[Any]) -> None:
            self._background_tasks.discard(done)
            if not done.cancelled() and done.exception() is not None:
                logger.error("WebSocket background task failed: %s", done.exception())

        task.add_done_callback(finished)

    def schedule_match_drain(self, match_id: UUID) -> None:
        if self._shutting_down:
            return
        self._dirty_matches.add(match_id)
        task = self._match_tasks.get(match_id)
        if task is None or task.done():
            task = asyncio.create_task(self._drain_match(match_id))
            self._match_tasks[match_id] = task
            self._track_task(task)

    def schedule_catch_up(self) -> None:
        for match_id in tuple(self.subscriptions):
            self.schedule_match_drain(match_id)

    async def _drain_match(self, match_id: UUID) -> None:
        try:
            while match_id in self._dirty_matches and not self._shutting_down:
                self._dirty_matches.discard(match_id)
                await self._publish_match_snapshot(match_id)
        finally:
            self._match_tasks.pop(match_id, None)
            if match_id in self._dirty_matches and not self._shutting_down:
                self.schedule_match_drain(match_id)

    async def register(self, subscription: Subscription, *, max_per_user: int = 5) -> bool:
        async with self.lock:
            if subscription.user_id is not None and len(
                self.subscriptions_by_user.get(subscription.user_id, ())
            ) >= max_per_user:
                return False
            self.subscriptions.setdefault(subscription.match_id, set()).add(subscription)
            if subscription.user_id is not None:
                self.subscriptions_by_user.setdefault(subscription.user_id, set()).add(subscription)
            logger.info("WebSocket connected; active_match_subscriptions=%s", sum(map(len, self.subscriptions.values())))
            return True

    def prime_match_state(self, subscription: Subscription, event: dict[str, object] | None) -> None:
        subscription.last_match_state_key = _match_state_key(event)

    def _remove_locked(self, subscription: Subscription) -> None:
        current = self.subscriptions.get(subscription.match_id)
        if current is not None:
            current.discard(subscription)
            if not current:
                self.subscriptions.pop(subscription.match_id, None)
        if subscription.user_id is not None:
            user_subscriptions = self.subscriptions_by_user.get(subscription.user_id)
            if user_subscriptions is not None:
                user_subscriptions.discard(subscription)
                if not user_subscriptions:
                    self.subscriptions_by_user.pop(subscription.user_id, None)

    async def unregister(self, subscription: Subscription) -> None:
        async with self.lock:
            self._remove_locked(subscription)
            logger.info("WebSocket disconnected; active_match_subscriptions=%s", sum(map(len, self.subscriptions.values())))

    async def disconnect_user(self, user_id: UUID) -> None:
        """Revoke this user's sockets in this API process only.

        Cross-process logout fan-out is intentionally not provided; a future
        multi-worker deployment needs shared revocation delivery to guarantee
        immediate closure across every instance.
        """
        async with self.lock:
            targets = tuple(self.subscriptions_by_user.get(user_id, ()))
            for sub in targets:
                sub.closed = True
                self._remove_locked(sub)
        await asyncio.gather(
            *(sub.websocket.close(code=4401, reason="Authentication revoked") for sub in targets),
            return_exceptions=True,
        )

    async def catch_up(self, match_id: UUID | None = None) -> None:
        async with self.lock:
            match_ids = tuple(key for key in self.subscriptions if match_id is None or key == match_id)
        for key in match_ids:
            self.schedule_match_drain(key)
        tasks = tuple(self._match_tasks[key] for key in match_ids if key in self._match_tasks)
        if tasks:
            await asyncio.gather(*tasks)

    async def _publish_match_snapshot(self, match_id: UUID) -> None:
        async with self.lock:
            targets = tuple(self.subscriptions.get(match_id, ()))
            if not targets:
                return
            since_ball = min(sub.last_enqueued for sub in targets)
            since_chat = min(sub.last_chat_enqueued for sub in targets)
            since_commentary = min(sub.last_commentary_enqueued for sub in targets)
        self.catch_up_runs += 1
        self.catch_up_queries += 4
        try:
            balls, chats, commentary = await self.run_db(
                replay_match_events, self.session_factory, match_id,
                since_ball, since_chat, since_commentary,
            )
            match_state = await self.run_db(replay_match_state, self.session_factory, match_id)
        except SQLAlchemyPoolTimeout:
            logger.exception("Persisted WebSocket replay timed out waiting for a database connection")
            return
        except Exception:
            logger.exception("Persisted WebSocket replay query failed; a later notification or reconnect will retry")
            return
        for sub in targets:
            async with sub.dispatch_lock:
                if sub.closed:
                    continue
                for events in (balls, chats, commentary):
                    for event in events:
                        if not self._enqueue(sub, event):
                            break
                if match_state is not None:
                    self._enqueue(sub, match_state)

    def _enqueue(self, sub: Subscription, event: dict[str, object]) -> bool:
        if sub.closed:
            return False
        if event.get("type") == "match.state":
            state_key = _match_state_key(event)
            if state_key == sub.last_match_state_key:
                return True
            try:
                sub.queue.put_nowait(event)
            except asyncio.QueueFull:
                sub.closed = True
                self._track_task(asyncio.create_task(
                    sub.websocket.close(code=1013, reason="Live queue overflow; reconnect to replay")
                ))
                return False
            sub.last_match_state_key = state_key
            return True
        is_chat = event.get("type") == "chat.message"
        is_commentary = event.get("type") == "ai.commentary"
        seq = int(event["chat_seq"] if is_chat else event["commentary_seq"] if is_commentary else event["seq"])
        cursor = sub.last_chat_enqueued if is_chat else sub.last_commentary_enqueued if is_commentary else sub.last_enqueued
        if seq <= cursor:
            return True
        try:
            sub.queue.put_nowait(event)
        except asyncio.QueueFull:
            sub.closed = True
            self._track_task(asyncio.create_task(
                sub.websocket.close(code=1013, reason="Live queue overflow; reconnect to replay")
            ))
            return False
        if is_chat:
            sub.last_chat_enqueued = seq
        elif is_commentary:
            sub.last_commentary_enqueued = seq
        else:
            sub.last_enqueued = seq
        return True

    async def publish_hint(self, match_id: UUID) -> None:
        await self._publish_match_snapshot(match_id)

    async def publish_chat_hint(self, match_id: UUID) -> None:
        await self._publish_match_snapshot(match_id)

    async def publish_commentary_hint(self, match_id: UUID) -> None:
        await self._publish_match_snapshot(match_id)

    async def shutdown(self) -> None:
        self._shutting_down = True
        tasks = tuple(self._background_tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._match_tasks.clear()
        self._dirty_matches.clear()
        async with self.lock:
            targets = [sub for group in self.subscriptions.values() for sub in group]
            self.subscriptions.clear()
            self.subscriptions_by_user.clear()
        await asyncio.gather(
            *(sub.websocket.close(code=1001, reason="Server shutting down") for sub in targets),
            return_exceptions=True,
        )


def publish_ball_notification(engine: Engine, match_id: UUID, seq: int) -> None:
    if engine.dialect.name != "postgresql":
        return
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "SELECT pg_notify(%s, %s)", (NOTIFY_CHANNEL, json.dumps({"match_id": str(match_id), "seq": seq}))
            )
    except Exception:
        # The ball has already committed. Listener catch-up and REST replay are
        # authoritative recovery paths, so notification failure is non-fatal.
        logger.exception("Could not publish a match notification after ball commit")


def publish_chat_notification(engine: Engine, match_id: UUID, chat_seq: int) -> None:
    if engine.dialect.name != "postgresql":
        return
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "SELECT pg_notify(%s, %s)",
                (CHAT_NOTIFY_CHANNEL, json.dumps({"match_id": str(match_id), "chat_seq": chat_seq})),
            )
    except Exception:
        logger.exception("Could not publish a chat notification after message commit")


def publish_commentary_notification(engine: Engine, match_id: UUID, commentary_seq: int) -> None:
    if engine.dialect.name != "postgresql":
        return
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "SELECT pg_notify(%s, %s)",
                (AI_NOTIFY_CHANNEL, json.dumps({"match_id": str(match_id), "commentary_seq": commentary_seq})),
            )
    except Exception:
        logger.exception("Could not publish an AI commentary notification after commit")


def publish_match_state_notification(engine: Engine, match_id: UUID) -> None:
    if engine.dialect.name != "postgresql":
        return
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "SELECT pg_notify(%s, %s)",
                (MATCH_STATE_NOTIFY_CHANNEL, json.dumps({"match_id": str(match_id)})),
            )
    except Exception:
        logger.exception("Could not publish a match-state notification after transition commit")


class NotificationListener:
    """Dedicated reconnecting psycopg LISTEN connection per API process."""

    def __init__(self, engine: Engine, manager: ConnectionManager):
        self.engine = engine
        self.manager = manager
        self.stop_event = threading.Event()
        self.backend_pid: int | None = None
        self.reconnect_count = 0
        self.thread = threading.Thread(target=self._run, name="krikbuzz-pg-listener", daemon=True)

    def start(self) -> None:
        self.manager.loop = asyncio.get_running_loop()
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            logger.error("PostgreSQL notification listener did not stop before the shutdown timeout")

    def _run(self) -> None:
        url = self.engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
        backoff_seconds = 0.5
        while not self.stop_event.is_set():
            try:
                with psycopg.connect(url, autocommit=True, connect_timeout=5) as connection:
                    self.backend_pid = connection.info.backend_pid
                    connection.execute(f"LISTEN {NOTIFY_CHANNEL}")
                    connection.execute(f"LISTEN {CHAT_NOTIFY_CHANNEL}")
                    connection.execute(f"LISTEN {AI_NOTIFY_CHANNEL}")
                    connection.execute(f"LISTEN {MATCH_STATE_NOTIFY_CHANNEL}")
                    logger.info("PostgreSQL notification listener connected")
                    self._schedule_catch_up()
                    backoff_seconds = 0.5
                    # Psycopg's timed iterator ends after the timeout. Keep the
                    # healthy LISTEN connection and request another iterator
                    # instead of falling through to the reconnect handler.
                    while not self.stop_event.is_set():
                        for notification in connection.notifies(timeout=1.0):
                            if self.stop_event.is_set():
                                break
                            try:
                                payload = json.loads(notification.payload)
                                match_id = UUID(payload["match_id"])
                                if notification.channel == CHAT_NOTIFY_CHANNEL:
                                    self._schedule_chat_match(match_id)
                                elif notification.channel == AI_NOTIFY_CHANNEL:
                                    self._schedule_commentary_match(match_id)
                                else:
                                    self._schedule_match(match_id)
                            except (ValueError, TypeError, KeyError, json.JSONDecodeError):
                                logger.warning("Ignoring malformed PostgreSQL event notification")
            except Exception:
                self.backend_pid = None
                if not self.stop_event.is_set():
                    self.reconnect_count += 1
                    logger.exception(
                        "PostgreSQL notification listener disconnected; reconnect_in_seconds=%.1f reconnect_count=%s",
                        backoff_seconds,
                        self.reconnect_count,
                    )
                    self.stop_event.wait(backoff_seconds)
                    backoff_seconds = min(backoff_seconds * 2, 30.0)

    def _schedule_match(self, match_id: UUID) -> None:
        loop = self.manager.loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self.manager.schedule_match_drain, match_id)

    def _schedule_chat_match(self, match_id: UUID) -> None:
        self._schedule_match(match_id)

    def _schedule_commentary_match(self, match_id: UUID) -> None:
        self._schedule_match(match_id)

    def _schedule_catch_up(self) -> None:
        loop = self.manager.loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self.manager.schedule_catch_up)
