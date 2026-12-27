import logging

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["health"])


@router.get("", response_model=dict[str, str])
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready", response_model=dict[str, str])
async def readiness(request: Request) -> dict[str, str]:
    def operation():
        engine = request.app.state.engine
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            logger.warning("Readiness check failed: database is unavailable")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "database_unavailable", "message": "Database is unavailable"},
            ) from exc
        return {"status": "ok"}

    return await request.app.state.database.run(operation)


@router.get("/pool", response_model=dict[str, object])
async def pool_status(request: Request) -> dict[str, object]:
    """Read in-process pool/WebSocket counters without acquiring a DB connection."""
    listener = getattr(request.app.state, "notification_listener", None)
    manager = request.app.state.websocket_manager
    diagnostics = getattr(request.app.state, "pool_diagnostics", None)
    return {
        "database_pool": diagnostics.snapshot() if diagnostics is not None else None,
        "active_database_operations": len(request.app.state.database.active),
        "websocket_connections": manager.active_connections,
        "websocket_background_tasks": manager.active_background_tasks,
        "notification_listener_reconnect_count": listener.reconnect_count if listener is not None else 0,
        "notification_catch_up_runs": manager.catch_up_runs,
        "notification_catch_up_queries": manager.catch_up_queries,
    }


@router.get("/background", response_model=dict[str, object])
async def background_readiness(request: Request) -> dict[str, object]:
    def operation():
        """Report separately managed processes from their own PostgreSQL liveness."""
        from app.simulator import simulator_controller_active
        from app.services.process_status import active_process_count

        engine = request.app.state.engine
        session_factory = request.app.state.session_factory
        try:
            simulator_heartbeats = active_process_count(session_factory, "simulator")
            simulator_running = simulator_controller_active(engine) and simulator_heartbeats > 0
            commentary_workers = active_process_count(session_factory, "commentary_worker")
            listener = getattr(request.app.state, "notification_listener", None)
            listener_connected = listener is None or listener.backend_pid is not None
            manager = request.app.state.websocket_manager
            pool_diagnostics = getattr(request.app.state, "pool_diagnostics", None)
        except SQLAlchemyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "background_status_unavailable", "message": "Background process status is unavailable"},
            ) from exc
        healthy = simulator_running and commentary_workers > 0 and listener_connected
        payload: dict[str, object] = {
            "status": "ok" if healthy else "degraded",
            "simulator": "running" if simulator_running else "not_running",
            "simulator_heartbeats": simulator_heartbeats,
            "commentary_workers": commentary_workers,
            "notification_listener": "connected" if listener_connected else "reconnecting",
            "notification_listener_reconnect_count": listener.reconnect_count if listener is not None else 0,
            "websocket_connections": manager.active_connections,
            "websocket_background_tasks": manager.active_background_tasks,
            "notification_catch_up_runs": manager.catch_up_runs,
            "notification_catch_up_queries": manager.catch_up_queries,
            "database_pool": pool_diagnostics.snapshot() if pool_diagnostics is not None else None,
        }
        if not healthy:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=payload)
        return payload

    return await request.app.state.database.run(operation)
