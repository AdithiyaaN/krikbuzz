"""Bounded cleanup of completed match-cycle history."""

import logging
import threading
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models.match import Innings, Match, MatchCycle

logger = logging.getLogger(__name__)
DEFAULT_CYCLE_DELETE_BATCH_SIZE = 10


def delete_old_completed_cycle_batch(
    session_factory: sessionmaker[Session],
    match_id: UUID,
    *,
    retention_limit: int = 15,
    batch_size: int = DEFAULT_CYCLE_DELETE_BATCH_SIZE,
) -> int:
    """Delete at most one batch of completed cycles older than the retained window.

    The database cascades cycle-owned innings, deliveries, commentary, markets,
    and predictions. Match-scoped chat, users, and commentary cursors are not
    cycle children and remain untouched.
    """
    if not 1 <= retention_limit <= 15:
        raise ValueError("retention_limit must be between 1 and 15")
    if batch_size < 1:
        raise ValueError("batch_size must be positive")

    with session_factory() as db:
        with db.begin():
            current_cycle_id = db.scalar(
                select(Innings.cycle_id)
                .join(Match, Match.current_innings_id == Innings.id)
                .where(Match.id == match_id)
            )
            candidates = select(MatchCycle.id).where(
                MatchCycle.match_id == match_id,
                MatchCycle.status == "completed",
            )
            candidate_ids = db.scalars(
                candidates.order_by(
                    func.coalesce(MatchCycle.completed_at, MatchCycle.started_at).desc(),
                    MatchCycle.id.desc(),
                )
                .offset(retention_limit)
                .limit(batch_size + int(current_cycle_id is not None))
            ).all()
            cycle_ids = [cycle_id for cycle_id in candidate_ids if cycle_id != current_cycle_id][:batch_size]
            if not cycle_ids:
                return 0
            result = db.execute(delete(MatchCycle).where(MatchCycle.id.in_(cycle_ids)))
            return int(result.rowcount or 0)


class CompletedCycleRetentionWorker:
    """Single background worker that drains cycle-retention batches on request."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        match_id: UUID,
        *,
        retention_limit: int = 15,
        batch_size: int = DEFAULT_CYCLE_DELETE_BATCH_SIZE,
    ) -> None:
        if not 1 <= retention_limit <= 15:
            raise ValueError("retention_limit must be between 1 and 15")
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self.session_factory = session_factory
        self.match_id = match_id
        self.retention_limit = retention_limit
        self.batch_size = batch_size
        self._requested = threading.Event()
        self._stopping = threading.Event()
        self._thread = threading.Thread(
            target=self._run,
            name="completed-cycle-retention",
            daemon=True,
        )

    def start(self) -> None:
        self._thread.start()

    def request_cleanup(self) -> None:
        self._requested.set()

    def stop(self) -> None:
        self._stopping.set()
        self._requested.set()
        if self._thread.is_alive():
            self._thread.join()

    def _run(self) -> None:
        while not self._stopping.is_set():
            self._requested.wait()
            if self._stopping.is_set():
                return
            self._requested.clear()
            deleted = 0
            try:
                while not self._stopping.is_set():
                    count = delete_old_completed_cycle_batch(
                        self.session_factory,
                        self.match_id,
                        retention_limit=self.retention_limit,
                        batch_size=self.batch_size,
                    )
                    if count == 0:
                        break
                    deleted += count
                if deleted:
                    logger.info("Completed match-cycle retention removed %s cycle(s)", deleted)
            except Exception:
                logger.exception("Completed match-cycle retention batch failed")
                if not self._stopping.wait(1):
                    self._requested.set()
