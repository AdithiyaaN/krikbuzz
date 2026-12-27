from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.cricket.statistics import calculate_statistics, format_overs
from app.models.ai import AiRateLimitLock
from app.models.match import Ball, Innings, Match, Team
from app.models.user import User
from app.services.matches import restore_innings_state


class AskRateLimited(Exception):
    pass


def consume_ask_rate_limit(db: Session, user_id: UUID, *, limit: int, window_seconds: int) -> None:
    is_pg = db.bind is not None and db.bind.dialect.name == "postgresql"
    now = db.scalar(select(func.clock_timestamp())) if is_pg else datetime.now(timezone.utc)
    if is_pg:
        db.execute(
            pg_insert(AiRateLimitLock)
            .values(user_id=user_id, window_started_at=now, request_count=0)
            .on_conflict_do_nothing()
        )
        row = db.scalar(select(AiRateLimitLock).where(AiRateLimitLock.user_id == user_id).with_for_update())
    else:
        row = db.get(AiRateLimitLock, user_id)
        if row is None:
            row = AiRateLimitLock(user_id=user_id, window_started_at=now, request_count=0)
            db.add(row)
            db.flush()
    assert row is not None
    window_started_at = row.window_started_at
    if window_started_at.tzinfo is None:
        window_started_at = window_started_at.replace(tzinfo=timezone.utc)
    if now - window_started_at >= timedelta(seconds=window_seconds):
        row.window_started_at = now
        row.request_count = 0
    if row.request_count >= limit:
        db.rollback()
        raise AskRateLimited
    row.request_count += 1
    db.commit()


def _intent(question: str) -> str | None:
    q = question.casefold()
    if any(term in q for term in ("required run rate", "run rate required", "rate required")):
        return "required_run_rate"
    if any(term in q for term in ("how many runs did the last over", "last over", "previous over")):
        return "last_over"
    if any(term in q for term in ("partnership", "stand together")):
        return "partnership"
    if any(term in q for term in ("highest individual", "highest score", "top scorer")):
        return "highest_batter"
    if any(term in q for term in ("bowling figures", "bowler figures", "runs conceded", "bowler economy")):
        return "bowler_figures"
    if any(term in q for term in ("batter score", "batter's score", "batter runs", "how many runs did")):
        return "batter_score"
    if any(term in q for term in ("boundary", "boundaries", "fours", "sixes")):
        return "boundaries"
    if any(term in q for term in ("who is bowling", "who's bowling", "current bowler", "bowling now")):
        return "bowler"
    if any(term in q for term in ("who is batting", "who's batting", "batters", "batsmen", "at the crease")):
        return "batters"
    if any(term in q for term in ("how many wickets", "wickets fallen", "wickets have fallen")):
        return "wickets"
    if any(term in q for term in ("how many runs", "runs needed", "runs to win", "need to win", "chase")):
        return "runs_needed"
    if any(term in q for term in ("run rate", "scoring rate")):
        return "run_rate"
    if any(term in q for term in ("current score", "score now", "score at", "what is the score", "what's the score")):
        return "score"
    return None


def _fact(key: str, value: object, reference: str | None = None) -> dict[str, str | None]:
    return {"key": key, "value": str(value), "source": "PostgreSQL persisted match data", "reference": reference}


def retrieve_answer_facts(db: Session, match: Match, question: str) -> tuple[str | None, dict[str, object], list[dict[str, str | None]], str]:
    intent = _intent(question)
    if intent is None:
        return None, {}, [], "I can answer questions about the current score, chase, run rates, batters, bowler, over, wickets, boundaries, highest individual score, and partnership."
    innings = db.get(Innings, match.current_innings_id) if match.current_innings_id else None
    if innings is None:
        return intent, {}, [], "There is no persisted innings data available for this match yet."
    state = restore_innings_state(db, match, innings)
    stats = calculate_statistics(state)
    facts: dict[str, object] = {
        "innings": innings.innings_number,
        "score": state.total_runs,
        "wickets": state.wickets,
        "legal_balls": state.legal_balls,
        "overs": format_overs(state.legal_balls),
        "run_rate": round(stats.run_rate, 2),
        "innings_status": state.status.value,
        "target": innings.target,
        "overs_limit": innings.overs_limit,
    }
    if innings.target is not None:
        facts["runs_needed"] = max(0, innings.target - state.total_runs)
        remaining = max(0, innings.overs_limit * 6 - state.legal_balls)
        facts["balls_remaining"] = remaining
        facts["required_run_rate"] = round(max(0, innings.target - state.total_runs) * 6 / remaining, 2) if remaining else None
    home = db.get(Team, innings.batting_team_id)
    away = db.get(Team, innings.bowling_team_id)
    facts["batting_team"] = home.short_name if home else "unknown"
    facts["bowling_team"] = away.short_name if away else "unknown"
    facts["striker"] = state.striker_id
    facts["non_striker"] = state.non_striker_id
    facts["bowler"] = state.current_bowler_id
    facts["highest_batter"] = max(stats.batters.values(), key=lambda item: (item.runs, item.batter_id)).model_dump() if stats.batters else None
    facts["batter_statistics"] = {key: item.model_dump() for key, item in stats.batters.items()}
    facts["bowler_statistics"] = {key: item.model_dump() for key, item in stats.bowlers.items()}
    facts["fours"] = sum(item.fours for item in stats.batters.values())
    facts["sixes"] = sum(item.sixes for item in stats.batters.values())

    balls = db.scalars(select(Ball).where(Ball.innings_id == innings.id).order_by(Ball.seq.asc())).all()
    last_over = balls[-1].over_number if balls else 0
    last_over_balls = [ball for ball in balls if ball.over_number == last_over]
    facts["last_over_number"] = last_over
    facts["last_over_runs"] = sum(ball.total_runs for ball in last_over_balls)
    facts["last_over_wickets"] = sum(ball.wicket_type is not None for ball in last_over_balls)
    facts["last_over_legal_balls"] = sum(ball.is_legal for ball in last_over_balls)

    last_wicket_index = max((index for index, ball in enumerate(balls) if ball.wicket_type is not None), default=-1)
    partnership_balls = balls[last_wicket_index + 1 :]
    facts["partnership_runs"] = sum(ball.total_runs for ball in partnership_balls)
    facts["partnership_balls"] = len(partnership_balls)

    references = {
        "score": f"innings:{innings.id}", "wickets": f"innings:{innings.id}", "overs": f"innings:{innings.id}",
        "run_rate": f"innings:{innings.id}", "required_run_rate": f"innings:{innings.id}",
        "last_over_runs": f"innings:{innings.id}/over:{last_over}", "highest_batter": f"innings:{innings.id}/scorecard",
        "partnership_runs": f"innings:{innings.id}/current-partnership", "fours": f"innings:{innings.id}/scorecard",
    }
    relevant_keys: dict[str, list[str]] = {
        "score": ["score", "wickets", "overs", "innings"],
        "runs_needed": ["runs_needed", "target", "score", "balls_remaining"],
        "run_rate": ["run_rate", "score", "overs"],
        "required_run_rate": ["required_run_rate", "runs_needed", "balls_remaining", "score"],
        "batters": ["striker", "non_striker", "batting_team"],
        "bowler": ["bowler", "bowling_team"],
        "wickets": ["wickets", "score", "overs"],
        "last_over": ["last_over_number", "last_over_runs", "last_over_wickets", "last_over_legal_balls"],
        "highest_batter": ["highest_batter"],
        "batter_score": ["batter_statistics"],
        "bowler_figures": ["bowler", "bowler_statistics"],
        "boundaries": ["fours", "sixes"],
        "partnership": ["striker", "non_striker", "partnership_runs", "partnership_balls"],
    }
    keys = relevant_keys[intent]
    if intent == "runs_needed" and innings.target is None:
        return intent, {}, [], "This innings has no chase target, so runs required to win are unavailable."
    if intent == "required_run_rate" and facts.get("required_run_rate") is None:
        return intent, {}, [], "The required run rate is unavailable because no balls remain in this innings."
    values = {key: facts[key] for key in keys if key in facts and facts[key] is not None}
    public_facts = [_fact(key, value, references.get(key)) for key, value in values.items()]
    answer = _deterministic_answer(intent, facts)
    return intent, values, public_facts, answer


def _deterministic_answer(intent: str, facts: dict[str, object]) -> str:
    if intent == "score":
        return f"The score is {facts['score']}/{facts['wickets']} after {facts['overs']} overs in innings {facts['innings']}."
    if intent == "runs_needed":
        return f"The batting side needs {facts['runs_needed']} runs from {facts['balls_remaining']} legal balls to reach the target of {facts['target']}."
    if intent == "run_rate":
        return f"The current run rate is {facts['run_rate']} runs per over, with {facts['score']} runs from {facts['overs']} overs."
    if intent == "required_run_rate":
        return f"The required run rate is {facts['required_run_rate']} runs per over; {facts['runs_needed']} runs are needed from {facts['balls_remaining']} legal balls."
    if intent == "batters":
        return f"The batting side is {facts['batting_team']}; the persisted striker and non-striker IDs are {facts['striker']} and {facts['non_striker']}."
    if intent == "bowler":
        return f"The persisted current bowler ID is {facts['bowler']} for {facts['bowling_team']}."
    if intent == "wickets":
        return f"{facts['wickets']} wickets have fallen; the score is {facts['score']}/{facts['wickets']} after {facts['overs']} overs."
    if intent == "last_over":
        return f"Over {facts['last_over_number']} produced {facts['last_over_runs']} runs and {facts['last_over_wickets']} wickets across {facts['last_over_legal_balls']} legal balls."
    if intent == "highest_batter":
        batter = facts["highest_batter"]
        return f"The highest individual score is {batter['runs']} by batter ID {batter['batter_id']}."
    if intent == "batter_score":
        batter_rows = facts["batter_statistics"]
        if not batter_rows:
            return "Batter score information is unavailable."
        return "Batter scores: " + "; ".join(
            f"batter ID {item['batter_id']} has {item['runs']} runs from {item['balls_faced']} balls"
            for item in sorted(batter_rows.values(), key=lambda row: row["batter_id"])
        ) + "."
    if intent == "bowler_figures":
        bowler_rows = facts["bowler_statistics"]
        if not bowler_rows:
            return "Bowler figures are unavailable."
        return "Bowler figures: " + "; ".join(
            f"bowler ID {item['bowler_id']} conceded {item['runs_conceded']} runs and took {item['wickets']} wickets"
            for item in sorted(bowler_rows.values(), key=lambda row: row["bowler_id"])
        ) + "."
    if intent == "boundaries":
        return f"The innings has {facts['fours']} fours and {facts['sixes']} sixes."
    if intent == "partnership":
        return f"The current partnership has added {facts['partnership_runs']} runs from {facts['partnership_balls']} deliveries for batter IDs {facts['striker']} and {facts['non_striker']}."
    return "That information is unavailable from the persisted match data."


_NUMBER_WORDS = {
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
    "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred",
}
_NUMBER_WORD_VALUES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
}


def answer_has_only_grounded_numbers(answer: str, facts: dict[str, object]) -> bool:
    allowed = set(re.findall(r"\d+(?:\.\d+)?", " ".join(str(value) for value in facts.values())))
    found_digits = set(re.findall(r"\d+(?:\.\d+)?", answer))
    if not found_digits <= allowed:
        return False
    allowed_values = {int(value) for value in allowed if value.isdigit()}
    words = set(re.findall(r"\b[a-z]+\b", answer.casefold())) & _NUMBER_WORDS
    return all(_NUMBER_WORD_VALUES[word] in allowed_values for word in words)


def _numeric_value(token: str) -> str:
    value = _NUMBER_WORD_VALUES.get(token.casefold())
    return str(value) if value is not None else token


def _same_number(claim: str, expected: object) -> bool:
    expected_text = str(expected)
    if claim == expected_text:
        return True
    try:
        return float(claim) == float(expected_text)
    except (TypeError, ValueError):
        return False


def _fact_values(facts: dict[str, object], field: str) -> list[object]:
    direct: dict[str, str] = {
        "score": "score", "wickets": "wickets", "overs": "overs", "innings": "innings",
        "run_rate": "run_rate", "required_run_rate": "required_run_rate", "target": "target",
        "runs_needed": "runs_needed", "balls_remaining": "balls_remaining", "legal_balls": "legal_balls",
        "last_over_number": "last_over_number", "last_over_runs": "last_over_runs",
        "last_over_wickets": "last_over_wickets", "last_over_legal_balls": "last_over_legal_balls",
        "partnership_runs": "partnership_runs", "partnership_balls": "partnership_balls",
        "fours": "fours", "sixes": "sixes",
    }
    if field in direct:
        value = facts.get(direct[field])
        return [] if value is None else [value]
    if field == "batter_runs":
        highest = facts.get("highest_batter")
        if isinstance(highest, dict) and "highest" in str(facts.get("_claim_context", "")):
            return [highest.get("runs")] if highest.get("runs") is not None else []
        rows = facts.get("batter_statistics")
        if isinstance(rows, dict):
            context = str(facts.get("_claim_context", ""))
            selected = re.search(r"batter(?:\s+id)?\s+([a-z0-9_-]+)", context, re.IGNORECASE)
            if selected:
                selector = selected.group(1)
                row = rows.get(selector) or next(
                    (item for key, item in rows.items() if str(key).endswith(f"-{selector}")), None
                )
                return [row["runs"]] if isinstance(row, dict) and row.get("runs") is not None else []
            return [row["runs"] for row in rows.values() if isinstance(row, dict) and row.get("runs") is not None]
        return [highest.get("runs")] if isinstance(highest, dict) and highest.get("runs") is not None else []
    if field == "batter_balls":
        rows = facts.get("batter_statistics")
        return [row["balls_faced"] for row in rows.values() if isinstance(row, dict) and row.get("balls_faced") is not None] if isinstance(rows, dict) else []
    if field == "batter_strike_rate":
        rows = facts.get("batter_statistics")
        return [row["strike_rate"] for row in rows.values() if isinstance(row, dict) and row.get("strike_rate") is not None] if isinstance(rows, dict) else []
    if field == "bowler_runs" or field == "bowler_wickets" or field == "bowler_balls" or field == "bowler_economy":
        rows = facts.get("bowler_statistics")
        if not isinstance(rows, dict):
            return []
        context = str(facts.get("_claim_context", ""))
        selected = re.search(r"bowler(?:\s+id)?\s+([a-z0-9_-]+)", context, re.IGNORECASE)
        values: list[dict[str, object]] = []
        row = None
        if selected:
            selector = selected.group(1)
            row = rows.get(selector) or next(
                (item for key, item in rows.items() if str(key).endswith(f"-{selector}")), None
            )
        if isinstance(row, dict):
            values = [row]
        else:
            values = [row for row in rows.values() if isinstance(row, dict)]
        key = {"bowler_runs": "runs_conceded", "bowler_wickets": "wickets", "bowler_balls": "legal_balls", "bowler_economy": "economy"}[field]
        return [row[key] for row in values if row.get(key) is not None]
    if field == "player_id":
        values: list[str] = []
        for key in ("batter_statistics", "bowler_statistics"):
            rows = facts.get(key)
            if isinstance(rows, dict):
                values.extend(str(item) for item in rows)
        return [match.group(0) for value in values if (match := re.search(r"\d+", value))]
    return []


def _field_for_numeric_claim(before: str, after: str) -> str | None:
    context = f"{before[-70:]} {after[:35]}".casefold()
    suffix = after[:35].casefold()
    if re.search(r"\b(?:batter|bowler)(?:\s+id)?\s+[a-z_-]*$", before.casefold()):
        return "player_id"
    if re.search(r"\binnings?\s*$", before.casefold()) or re.match(r"\s*innings?\b", suffix):
        return "innings"
    has_rate_context = bool(re.search(r"\b(?:required\s+)?run\s+rate\b|\beconomy\b|\bstrike rate\b", context))
    has_conflicting_unit = bool(re.match(r"\s*(?:overs?|wickets?|fours|sixes|balls?)\b", suffix))
    if has_rate_context and not has_conflicting_unit:
        if "required" in context:
            return "required_run_rate"
        if "economy" in context and "bowler" in context:
            return "bowler_economy"
        if "strike rate" in context:
            return "batter_strike_rate"
        return "run_rate"
    if re.match(r"\s*overs?\b", suffix):
        if re.search(r"\bafter\s*$", before.casefold()[-20:]) or "bowler" in context:
            return "bowler_balls" if "bowler" in context else "overs"
        return "overs"
    if re.match(r"\s*wickets?\b", suffix):
        if "last over" in context or re.search(r"\bover\s+\d+", context):
            return "last_over_wickets"
        if "bowler" in context or "bowling figures" in context:
            return "bowler_wickets"
        return "wickets"
    if re.match(r"\s*(?:fours|boundaries)\b", suffix):
        return "fours"
    if re.match(r"\s*sixes\b", suffix):
        return "sixes"
    if re.match(r"\s*legal balls?\b", suffix) or re.search(r"\blegal balls?\s*$", before.casefold()):
        return "balls_remaining" if "remain" in context else "legal_balls"
    if re.search(r"\bballs?\b", suffix) and not re.match(r"\s*runs?\b", suffix):
        if "remain" in context or "need" in context:
            return "balls_remaining"
        if "bowler" in context:
            return "bowler_balls"
        if "batter" in context or "player" in context:
            return "batter_balls"
        return None
    if re.search(r"\bruns?\b", suffix):
        if any(term in context for term in ("need", "needed", "to win", "chase")):
            return "runs_needed"
        if "target" in context:
            return "target"
        if "partnership" in context:
            return "partnership_runs"
        if "last over" in context or re.search(r"\bover\s+\d+", context):
            return "last_over_runs"
        if "bowler" in context or "conceded" in context:
            return "bowler_runs"
        if "batter" in context or "individual score" in context or "scorer" in context:
            return "batter_runs"
        if any(term in context for term in ("score", "total", "innings")):
            return "score"
        return None
    if re.search(r"\b(?:score|total)\b", context):
        if "highest" in context or "individual" in context:
            return "batter_runs"
        return "score"
    if re.search(r"\bover\s*$", before.casefold()):
        return "last_over_number"
    if re.search(r"\bover\b", suffix):
        return "last_over_number"
    if "batter id" in context or "bowler id" in context:
        return "player_id"
    return None


def answer_has_field_grounded_numbers(answer: str, facts: dict[str, object]) -> bool:
    """Require each numeric claim to match its named persisted statistic."""
    slash_pairs: list[tuple[int, int, str, str]] = []
    consumed: set[tuple[int, int]] = set()
    for match in re.finditer(r"(?<![\d.])(\d+(?:\.\d+)?)\s*/\s*(\d+)(?![\d.])", answer):
        slash_pairs.append((match.start(1), match.start(2), match.group(1), match.group(2)))
        consumed.update(((match.start(1), match.end(1)), (match.start(2), match.end(2))))
    for score_pos, wickets_pos, score_value, wickets_value in slash_pairs:
        if not any(_same_number(score_value, value) for value in _fact_values(facts, "score")):
            return False
        if not any(_same_number(wickets_value, value) for value in _fact_values(facts, "wickets")):
            return False

    token_pattern = r"\d+(?:\.\d+)?|\b(?:" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r")\b"
    for match in re.finditer(token_pattern, answer, flags=re.IGNORECASE):
        if (match.start(), match.end()) in consumed:
            continue
        before = answer[:match.start()]
        after = answer[match.end():]
        context = f"{before[-70:]} {after[:35]}"
        field = _field_for_numeric_claim(before, after)
        if field is None:
            return False
        value = _numeric_value(match.group(0))
        claim_facts = dict(facts)
        claim_facts["_claim_context"] = context
        if not any(_same_number(value, expected) for expected in _fact_values(claim_facts, field)):
            return False
    return True
