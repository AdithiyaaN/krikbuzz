from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.models.process import ProcessHeartbeat


def heartbeat(session_factory: sessionmaker[Session], instance_id: str, role: str) -> None:
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        db.execute(
            delete(ProcessHeartbeat).where(
                ProcessHeartbeat.last_seen_at < now - timedelta(days=1)
            )
        )
        row = db.get(ProcessHeartbeat, instance_id)
        if row is None:
            db.add(ProcessHeartbeat(instance_id=instance_id, role=role, started_at=now, last_seen_at=now))
        else:
            row.last_seen_at = now
            row.role = role
        db.commit()


def stop_heartbeat(session_factory: sessionmaker[Session], instance_id: str) -> None:
    with session_factory() as db:
        db.execute(delete(ProcessHeartbeat).where(ProcessHeartbeat.instance_id == instance_id))
        db.commit()


def active_process_count(session_factory: sessionmaker[Session], role: str, *, stale_after_seconds: int = 35) -> int:
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        return len(db.scalars(
            select(ProcessHeartbeat.instance_id).where(
                ProcessHeartbeat.role == role,
                ProcessHeartbeat.last_seen_at >= now - timedelta(seconds=stale_after_seconds),
            )
        ).all())
