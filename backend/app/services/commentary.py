from __future__ import annotations

import asyncio
import logging
import re
import socket
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import Sequence, case, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models.ai import Commentary, CommentaryCursor
from app.models.match import Ball, Innings, Match, Team
from app.services.ai import GenerationRequest, ProviderUnavailable, TextGenerationProvider
from app.services.ask_match import answer_has_only_grounded_numbers
from app.services.websocket import publish_commentary_notification
from app.services.process_status import heartbeat, stop_heartbeat

logger = logging.getLogger(__name__)
COMMENTARY_SCAN_BATCH = 100
COMMENTARY_OUTPUT_MAX_CHARS = 500


def _delivery_context(db: Session, ball: Ball) -> dict[str, object]:
    innings = db.get(Innings, ball.innings_id)
    match = db.get(Match, ball.match_id)
    if innings is None or match is None:
        raise ValueError("persisted delivery is missing its match context")
    batting = db.get(Team, innings.batting_team_id)
    bowling = db.get(Team, innings.bowling_team_id)
    deliveries = db.scalars(
        select(Ball).where(Ball.innings_id == innings.id, Ball.seq <= ball.seq).order_by(Ball.seq.asc())
    ).all()
    runs = sum(item.total_runs for item in deliveries)
    wickets = sum(item.wicket_type is not None for item in deliveries)
    legal_balls = sum(item.is_legal for item in deliveries)
    over_deliveries = [item for item in deliveries if item.over_number == ball.over_number]
    over_runs = sum(item.total_runs for item in over_deliveries)
    over_legal = sum(item.is_legal for item in over_deliveries)
    previous_deliveries = deliveries[:-1]
    previous_partnership_start = max(
        (index + 1 for index, item in enumerate(previous_deliveries) if item.wicket_type is not None),
        default=0,
    )
    partnership_before = sum(item.total_runs for item in previous_deliveries[previous_partnership_start:])
    partnership_after = 0 if ball.wicket_type is not None else partnership_before + ball.total_runs
    remaining = max(0, innings.overs_limit * 6 - legal_balls)
    needed = max(0, innings.target - runs) if innings.target is not None else None
    required_rate = round(needed * 6 / remaining, 2) if needed is not None and remaining else None
    previous_legal = legal_balls - int(ball.is_legal)
    previous_runs = runs - ball.total_runs
    previous_remaining = max(0, innings.overs_limit * 6 - previous_legal)
    previous_needed = max(0, innings.target - previous_runs) if innings.target is not None else None
    previous_rate = round(previous_needed * 6 / previous_remaining, 2) if previous_needed is not None and previous_remaining else None
    extras = dict(ball.extras or {})
    return {
        "match_slug": match.slug,
        "innings": innings.innings_number,
        "batting_team": batting.short_name if batting else "unknown",
        "bowling_team": bowling.short_name if bowling else "unknown",
        "score": runs,
        "wickets": wickets,
        "legal_balls": legal_balls,
        "overs": f"{legal_balls // 6}.{legal_balls % 6}",
        "run_rate": round(runs * 6 / legal_balls, 2) if legal_balls else 0.0,
        "target": innings.target,
        "runs_needed": needed,
        "balls_remaining": remaining if innings.target is not None else None,
        "required_run_rate": required_rate,
        "previous_required_run_rate": previous_rate,
        "delivery": {
            "seq": ball.seq,
            "over": ball.over_number,
            "ball": ball.ball_number,
            "striker_id": ball.striker_id,
            "non_striker_id": ball.non_striker_id,
            "bowler_id": ball.bowler_id,
            "batter_runs": ball.batter_runs,
            "total_runs": ball.total_runs,
            "extras": extras,
            "wicket_type": ball.wicket_type,
            "dismissed_batter_id": ball.dismissed_batter_id,
            "is_legal": ball.is_legal,
        },
        "over_runs": over_runs,
        "over_legal_balls": over_legal,
        "over_complete": over_legal >= 6,
        "partnership_runs_before_delivery": partnership_before,
        "partnership_runs": partnership_after,
        "partnership_balls": len(previous_deliveries) - previous_partnership_start + int(ball.wicket_type is None),
    }


def commentary_type_for(context: dict[str, object], settings: Settings) -> str:
    delivery = context["delivery"]
    assert isinstance(delivery, dict)
    if delivery.get("wicket_type"):
        return "wicket"
    extras = dict(delivery.get("extras") or {})
    if int(extras.get("wide", 0) or 0) > 0:
        return "wide"
    if int(extras.get("no_ball", 0) or 0) > 0:
        return "no_ball"
    if int(extras.get("bye", 0) or 0) > 0:
        return "bye"
    if int(extras.get("leg_bye", 0) or 0) > 0:
        return "leg_bye"
    if delivery.get("batter_runs") in (4, 6):
        return "boundary"
    if context.get("over_complete"):
        return "over_complete"
    partnership = int(context.get("partnership_runs", 0))
    before = int(context.get("partnership_runs_before_delivery", 0))
    if before < settings.ai_commentary_min_partnership_runs <= partnership:
        return "partnership"
    current_rate = context.get("required_run_rate")
    previous_rate = context.get("previous_required_run_rate")
    if (
        current_rate is not None
        and float(current_rate) >= settings.ai_commentary_required_rate_threshold
        and (previous_rate is None or float(current_rate) - float(previous_rate) >= 1.0)
    ):
        return "chase_situation"
    if sum(int(value or 0) for value in extras.values()) >= 3:
        return "extras"
    if delivery.get("batter_runs") == 0 and delivery.get("total_runs") == 0:
        return "dot"
    return "runs"


def _insert_cursor(db: Session, match_id: UUID) -> None:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(pg_insert(CommentaryCursor).values(match_id=match_id, last_ball_seq=0).on_conflict_do_nothing())
    else:
        if db.get(CommentaryCursor, match_id) is None:
            db.add(CommentaryCursor(match_id=match_id, last_ball_seq=0))
            db.flush()


def scan_for_commentary_jobs(session_factory: sessionmaker[Session], settings: Settings) -> int:
    """Durably schedule every newly persisted ball without touching delivery writes."""
    created = 0
    with session_factory() as db:
        match_ids = list(db.scalars(select(Match.id).order_by(Match.created_at.asc())).all())
    for match_id in match_ids:
        with session_factory() as db:
            with db.begin():
                _insert_cursor(db, match_id)
                cursor = db.scalar(
                    select(CommentaryCursor).where(CommentaryCursor.match_id == match_id).with_for_update()
                )
                assert cursor is not None
                balls = db.scalars(
                    select(Ball)
                    .where(Ball.match_id == match_id, Ball.seq > cursor.last_ball_seq)
                    .order_by(Ball.seq.asc())
                    .limit(COMMENTARY_SCAN_BATCH)
                ).all()
                existing_ball_ids = set()
                if balls:
                    existing_ball_ids = set(db.scalars(
                        select(Commentary.ball_id).where(
                            Commentary.ball_id.in_([ball.id for ball in balls]),
                            Commentary.ball_id.is_not(None),
                        )
                    ).all())
                for ball in balls:
                    if ball.id in existing_ball_ids:
                        continue
                    context = _delivery_context(db, ball)
                    commentary_type = commentary_type_for(context, settings)
                    db.add(
                        Commentary(
                            match_id=match_id,
                            ball_id=ball.id,
                            commentary_type=commentary_type,
                            generation_status="pending",
                            attempt_count=0,
                            max_attempts=settings.ai_commentary_max_attempts,
                        )
                    )
                    created += 1
                if balls:
                    cursor.last_ball_seq = balls[-1].seq
    return created


def _recover_abandoned_jobs(db: Session, now: datetime, lease_seconds: int) -> None:
    db.execute(
        update(Commentary)
        .where(Commentary.generation_status == "processing", Commentary.locked_at < now - timedelta(seconds=lease_seconds))
        .values(
            generation_status="pending",
            available_at=now,
            locked_at=None,
            locked_by=None,
            last_error=case(
                (Commentary.attempt_count >= Commentary.max_attempts, "fallback_after_worker_lease"),
                else_="worker_lease_expired",
            ),
        )
    )


def claim_commentary_job(session_factory: sessionmaker[Session], *, worker_id: str, lease_seconds: int) -> UUID | None:
    with session_factory() as db:
        with db.begin():
            now = db.scalar(select(func.clock_timestamp())) if db.bind and db.bind.dialect.name == "postgresql" else datetime.now(timezone.utc)
            _recover_abandoned_jobs(db, now, lease_seconds)
            job = db.scalar(
                select(Commentary)
                .where(Commentary.generation_status == "pending", Commentary.available_at <= now)
                .order_by(Commentary.created_at.asc(), Commentary.id.asc())
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if job is None:
                return None
            job.generation_status = "processing"
            job.attempt_count += 1
            job.locked_at = now
            job.locked_by = worker_id
            return job.id


def _commentary_instructions(commentary_type: str) -> str:
    return (
        "Write one concise cricket commentary sentence using only the supplied facts. "
        "Do not add a shot type, player name, action, emotion, score, statistic, or match detail not present in the facts. "
        "Delivery fields are observed facts; match-context fields are calculated from persisted deliveries. "
        "If a fact is absent, omit it. Keep the output under 500 characters. Commentary category: " + commentary_type
    )


def deterministic_commentary(commentary_type: str, context: dict[str, object]) -> str:
    delivery = context["delivery"]
    assert isinstance(delivery, dict)
    over = delivery["over"]
    ball_number = delivery["ball"]
    score = context["score"]
    wickets = context["wickets"]
    if commentary_type == "wicket":
        return f"A wicket falls ({delivery['wicket_type']}) at {over}.{ball_number}; the innings moves to {score}/{wickets}."
    if commentary_type == "boundary":
        runs = delivery["batter_runs"]
        boundary = "four" if runs == 4 else "six"
        return f"A {boundary} at {over}.{ball_number} takes the innings to {score}/{wickets}."
    if commentary_type == "over_complete":
        return f"End of over {over}: {context['over_runs']} runs; the innings is {score}/{wickets} after {context['overs']} overs."
    if commentary_type == "partnership":
        return f"The current partnership reached {context['partnership_runs']} runs over {context['partnership_balls']} deliveries."
    if commentary_type == "chase_situation":
        return f"The required rate is now {context['required_run_rate']} per over, with {context['runs_needed']} runs needed from {context['balls_remaining']} legal balls."
    if commentary_type == "extras":
        return f"{delivery['total_runs']} runs came from this delivery, including {delivery['extras']} in recorded extras."
    if commentary_type == "wide":
        return f"A wide adds {delivery['total_runs']} run{'s' if delivery['total_runs'] != 1 else ''} at {over}.{ball_number}."
    if commentary_type == "no_ball":
        return f"A no-ball adds {delivery['total_runs']} run{'s' if delivery['total_runs'] != 1 else ''} at {over}.{ball_number}."
    if commentary_type == "bye":
        return f"The batters run {delivery['total_runs']} bye run{'s' if delivery['total_runs'] != 1 else ''} at {over}.{ball_number}."
    if commentary_type == "leg_bye":
        return f"The delivery brings {delivery['total_runs']} leg-bye run{'s' if delivery['total_runs'] != 1 else ''} at {over}.{ball_number}."
    if commentary_type == "dot":
        return f"A dot ball at {over}.{ball_number} leaves the score at {score}/{wickets}."
    runs = int(delivery["total_runs"])
    if runs == 1:
        return f"The batters take a single at {over}.{ball_number}."
    if runs == 2:
        return f"Two runs come from the delivery at {over}.{ball_number}."
    if runs == 3:
        return f"The batters run three at {over}.{ball_number}."
    return f"The delivery at {over}.{ball_number} adds {runs} runs to the innings."


def _complete_job(session_factory: sessionmaker[Session], job_id: UUID, text_value: str, provider: str, model: str) -> tuple[UUID, int] | None:
    with session_factory() as db:
        with db.begin():
            job = db.scalar(select(Commentary).where(Commentary.id == job_id).with_for_update())
            if job is None or job.generation_status != "processing":
                return None
            if db.bind is not None and db.bind.dialect.name == "postgresql":
                db.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                    {"key": f"krikbuzz:ai-commentary-seq:{job.match_id}"},
                )
                sequence = Sequence(f"ai_commentary_seq_{job.match_id.hex}")
                with db.get_bind().begin() as connection:
                    sequence.create(connection, checkfirst=True)
                commentary_seq = int(db.scalar(select(sequence.next_value())))
            else:
                previous = db.scalar(
                    select(func.max(Commentary.commentary_seq)).where(Commentary.match_id == job.match_id)
                ) or 0
                commentary_seq = int(previous) + 1
            job.commentary_seq = commentary_seq
            job.content = text_value
            job.provider = provider
            job.model = model
            job.generation_status = "completed"
            job.locked_at = None
            job.locked_by = None
            job.last_error = None
            match_id = job.match_id
    return match_id, commentary_seq


def _record_failure(session_factory: sessionmaker[Session], job_id: UUID, error_code: str, retry_delay: int) -> None:
    with session_factory() as db:
        with db.begin():
            job = db.scalar(select(Commentary).where(Commentary.id == job_id).with_for_update())
            if job is None or job.generation_status != "processing":
                return
            job.last_error = error_code[:80]
            job.locked_at = None
            job.locked_by = None
            if job.attempt_count >= job.max_attempts:
                job.generation_status = "failed"
            else:
                job.generation_status = "pending"
                job.available_at = datetime.now(timezone.utc) + timedelta(seconds=retry_delay)
            logger.warning(
                "Commentary job failed; error_code=%s attempt=%s max_attempts=%s status=%s",
                job.last_error,
                job.attempt_count,
                job.max_attempts,
                job.generation_status,
            )


async def process_one_commentary_job(
    session_factory: sessionmaker[Session],
    provider: TextGenerationProvider | None,
    settings: Settings,
    *,
    worker_id: str | None = None,
) -> bool:
    worker_id = worker_id or f"{socket.gethostname()}:{id(asyncio.current_task())}"
    job_id = claim_commentary_job(session_factory, worker_id=worker_id, lease_seconds=settings.ai_commentary_lease_seconds)
    if job_id is None:
        return False
    with session_factory() as db:
        job = db.get(Commentary, job_id)
        if job is None or job.ball_id is None:
            _record_failure(session_factory, job_id, "missing_delivery", 1)
            return True
        ball = db.get(Ball, job.ball_id)
        if ball is None:
            _record_failure(session_factory, job_id, "missing_delivery", 1)
            return True
        context = _delivery_context(db, ball)
        commentary_type = job.commentary_type
        attempt = job.attempt_count
        max_attempts = job.max_attempts

    generated: str | None = None
    provider_name = "deterministic"
    model_name = ""
    if provider is not None and attempt <= max_attempts:
        provider_started = time.perf_counter()
        try:
            result = await asyncio.wait_for(
                provider.generate(
                    GenerationRequest(
                        task="cricket_commentary",
                        instructions=_commentary_instructions(commentary_type),
                        facts=context,
                        max_output_chars=COMMENTARY_OUTPUT_MAX_CHARS,
                    )
                ),
                timeout=settings.ai_request_timeout_seconds,
            )
            output = result.text.strip()
            if not output or len(output) > COMMENTARY_OUTPUT_MAX_CHARS or not answer_has_only_grounded_numbers(output, context):
                raise ProviderUnavailable("AI commentary failed output validation")
            generated = output
            provider_name = result.provider
            model_name = result.model
            logger.info(
                "Commentary provider request finished; elapsed_ms=%.3f outcome=success provider=%s",
                (time.perf_counter() - provider_started) * 1000,
                provider_name,
            )
        except Exception:
            logger.info(
                "Commentary provider request finished; elapsed_ms=%.3f outcome=failure",
                (time.perf_counter() - provider_started) * 1000,
            )
            if attempt < max_attempts:
                _record_failure(session_factory, job_id, "provider_error", min(2 ** (attempt - 1), 30))
                return True
            # Exhausted provider retries complete with a deterministic line so
            # persisted balls never remain without commentary.
            generated = deterministic_commentary(commentary_type, context)
            provider_name = "deterministic"
            model_name = ""
    if generated is None:
        generated = deterministic_commentary(commentary_type, context)
    completed = _complete_job(session_factory, job_id, generated, provider_name, model_name)
    if completed is not None:
        publish_commentary_notification(session_factory.kw["bind"], completed[0], completed[1])
    return True


async def run_commentary_worker(session_factory: sessionmaker[Session], provider: TextGenerationProvider | None, settings: Settings) -> None:
    worker_id = f"commentary:{socket.gethostname()}:{__import__('os').getpid()}:{id(asyncio.current_task())}"
    logger.info("Commentary worker started")
    last_heartbeat = 0.0
    try:
        failure_backoff = 1.0
        while True:
            try:
                if time.monotonic() - last_heartbeat >= 10:
                    await asyncio.to_thread(heartbeat, session_factory, worker_id, "commentary_worker")
                    last_heartbeat = time.monotonic()
                await asyncio.to_thread(scan_for_commentary_jobs, session_factory, settings)
                results = await asyncio.gather(*(
                    process_one_commentary_job(
                        session_factory, provider, settings, worker_id=f"{worker_id}:{index}"
                    )
                    for index in range(settings.ai_commentary_concurrency)
                ))
                if not any(results):
                    await asyncio.sleep(settings.ai_commentary_poll_seconds)
                failure_backoff = 1.0
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Commentary worker iteration failed")
                await asyncio.sleep(failure_backoff)
                failure_backoff = min(failure_backoff * 2, 30.0)
    finally:
        try:
            await asyncio.to_thread(stop_heartbeat, session_factory, worker_id)
        except Exception:
            logger.exception("Could not remove commentary worker heartbeat during shutdown")
        logger.info("Commentary worker stopped")
