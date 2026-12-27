import asyncio
import logging

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.api.routes.matches import _lookup_match
from app.models.ai import Commentary
from app.models.match import Match
from app.schemas.ai import AskMatchFact, AskMatchRequest, AskMatchResponse, CommentaryReplayResponse, CommentaryResponse
from app.services.ai import GenerationRequest, ProviderUnavailable
from app.services.ask_match import AskRateLimited, answer_has_field_grounded_numbers, consume_ask_rate_limit, retrieve_answer_facts

logger = logging.getLogger(__name__)
router = APIRouter(tags=["AI match capabilities"])


@router.post("/matches/{match_id}/ask", response_model=AskMatchResponse)
async def ask_match(
    match_id: str,
    payload: AskMatchRequest,
    request: Request,
    current_user: CurrentUser,
) -> AskMatchResponse:
    question = payload.question.strip()
    settings = request.app.state.settings
    if not question:
        raise HTTPException(status_code=422, detail="Question cannot be empty")
    if len(question) > settings.ai_ask_max_question_length:
        raise HTTPException(status_code=422, detail="Question exceeds the maximum length")
    def read_facts(db: Session):
        match: Match = _lookup_match(db, match_id)
        try:
            consume_ask_rate_limit(
                db,
                current_user.id,
                limit=settings.ai_ask_rate_limit,
                window_seconds=settings.ai_ask_rate_window_seconds,
            )
        except AskRateLimited:
            raise HTTPException(status_code=429, detail="Ask Match rate limit exceeded; try again shortly") from None

        return match.id, retrieve_answer_facts(db, match, question)

    resolved_id, (intent, facts, public_facts, fallback) = await request.app.state.database.session(read_facts)
    provider_name = "deterministic"
    model_name = ""
    answer = fallback
    provider = request.app.state.ask_text_provider
    if provider is not None and intent is not None and facts:
        try:
            result = await asyncio.wait_for(
                provider.generate(
                    GenerationRequest(
                        task="ask_match",
                        instructions=(
                            "Answer the user's cricket question using only the supplied persisted facts. "
                            "Do not calculate, infer, or invent any statistics. Do not mention any number unless it is present in the facts. "
                            "If facts do not answer the question, say the information is unavailable. Answer in one or two concise sentences."
                        ),
                        facts={"question": question, "verified_match_facts": facts},
                        max_output_chars=1000,
                    )
                ),
                timeout=settings.ask_ai_request_timeout_seconds,
            )
            generated = result.text.strip()
            if generated and len(generated) <= 1000 and answer_has_field_grounded_numbers(generated, facts):
                answer = generated
                provider_name = result.provider
                model_name = result.model
        except ProviderUnavailable as exc:
            # ProviderUnavailable messages contain only a generic failure or HTTP status.
            logger.info("Ask Match provider unavailable (%s); returning deterministic persisted facts", exc)
        except asyncio.TimeoutError:
            logger.info("Ask Match provider timed out; returning deterministic persisted facts")
        except Exception:
            # Provider errors are intentionally not returned or logged with request content.
            logger.info("Ask Match provider unavailable; returning deterministic persisted facts")
    return AskMatchResponse(
        answer=answer,
        match_id=resolved_id,
        facts=[AskMatchFact.model_validate(item) for item in public_facts],
        provider=provider_name,
        model=model_name,
    )


@router.get("/matches/{match_id}/commentary", response_model=CommentaryReplayResponse)
async def get_commentary(
    request: Request,
    match_id: str,
    since: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> CommentaryReplayResponse:
    def operation(db: Session):
        match = _lookup_match(db, match_id)
        rows = db.scalars(
            select(Commentary)
            .where(
                Commentary.match_id == match.id,
                Commentary.generation_status == "completed",
                Commentary.commentary_seq > since,
            )
            .order_by(Commentary.commentary_seq.asc())
            .limit(limit + 1)
        ).all()
        has_more = len(rows) > limit
        page = rows[:limit]
        latest_seq = int(
            db.scalar(
                select(func.max(Commentary.commentary_seq)).where(
                    Commentary.match_id == match.id,
                    Commentary.generation_status == "completed",
                )
            ) or 0
        )
        return CommentaryReplayResponse(
            match_id=match.id,
            since=since,
            latest_commentary_seq=latest_seq,
            next_since=page[-1].commentary_seq if has_more and page else None,
            has_more=has_more,
            commentary=[
                CommentaryResponse(
                    commentary_id=item.id,
                    match_id=item.match_id,
                    ball_id=item.ball_id,
                    commentary_seq=item.commentary_seq,
                    commentary_type=item.commentary_type,
                    content=item.content,
                    provider=item.provider or "deterministic",
                    model=item.model or "",
                    timestamp=item.updated_at,
                )
                for item in page
            ],
        )

    return await request.app.state.database.session(operation)
