from pydantic import BaseModel, ConfigDict

from app.cricket.types import DeliveryRecord, DismissalType, MatchState

BOWLER_WICKET_TYPES = {
    DismissalType.BOWLED,
    DismissalType.CAUGHT,
    DismissalType.LBW,
    DismissalType.STUMPED,
    DismissalType.HIT_WICKET,
}


class BatterStatistics(BaseModel):
    model_config = ConfigDict(frozen=True)

    batter_id: str
    runs: int
    balls_faced: int
    fours: int
    sixes: int
    strike_rate: float


class BowlerStatistics(BaseModel):
    model_config = ConfigDict(frozen=True)

    bowler_id: str
    legal_balls: int
    overs: str
    runs_conceded: int
    wickets: int
    economy: float


class ExtrasBreakdown(BaseModel):
    model_config = ConfigDict(frozen=True)

    wides: int = 0
    no_balls: int = 0
    byes: int = 0
    leg_byes: int = 0

    @property
    def total(self) -> int:
        return self.wides + self.no_balls + self.byes + self.leg_byes


class InningsStatistics(BaseModel):
    model_config = ConfigDict(frozen=True)

    total_runs: int
    wickets: int
    legal_balls: int
    overs: str
    run_rate: float
    batters: dict[str, BatterStatistics]
    bowlers: dict[str, BowlerStatistics]
    extras: ExtrasBreakdown


def format_overs(legal_balls: int) -> str:
    if legal_balls < 0:
        raise ValueError("legal_balls cannot be negative")
    return f"{legal_balls // 6}.{legal_balls % 6}"


def _bowler_runs(record: DeliveryRecord) -> int:
    return record.total_runs - record.bye_runs - record.leg_bye_runs


def calculate_statistics(state: MatchState) -> InningsStatistics:
    batter_runs: dict[str, int] = {}
    batter_balls: dict[str, int] = {}
    batter_fours: dict[str, int] = {}
    batter_sixes: dict[str, int] = {}
    bowler_balls: dict[str, int] = {}
    bowler_runs: dict[str, int] = {}
    bowler_wickets: dict[str, int] = {}
    extras = {"wides": 0, "no_balls": 0, "byes": 0, "leg_byes": 0}

    for record in state.deliveries:
        batter_runs[record.batter_id] = batter_runs.get(record.batter_id, 0) + record.batter_runs
        batter_balls[record.batter_id] = batter_balls.get(record.batter_id, 0) + int(record.batter_faced)
        batter_fours[record.batter_id] = batter_fours.get(record.batter_id, 0) + int(record.batter_runs == 4)
        batter_sixes[record.batter_id] = batter_sixes.get(record.batter_id, 0) + int(record.batter_runs == 6)
        bowler_balls[record.bowler_id] = bowler_balls.get(record.bowler_id, 0) + int(record.is_legal)
        bowler_runs[record.bowler_id] = bowler_runs.get(record.bowler_id, 0) + _bowler_runs(record)
        if record.wicket is not None and record.wicket.dismissal in BOWLER_WICKET_TYPES:
            bowler_wickets[record.bowler_id] = bowler_wickets.get(record.bowler_id, 0) + 1
        extras["wides"] += record.wide_runs
        extras["no_balls"] += record.no_ball_runs
        extras["byes"] += record.bye_runs
        extras["leg_byes"] += record.leg_bye_runs

    batter_ids = set(state.batting_order)
    bowler_ids = set(state.bowler_ids)
    batters = {
        batter_id: BatterStatistics(
            batter_id=batter_id,
            runs=batter_runs.get(batter_id, 0),
            balls_faced=batter_balls.get(batter_id, 0),
            fours=batter_fours.get(batter_id, 0),
            sixes=batter_sixes.get(batter_id, 0),
            strike_rate=(batter_runs.get(batter_id, 0) * 100 / batter_balls[batter_id])
            if batter_balls.get(batter_id, 0)
            else 0.0,
        )
        for batter_id in batter_ids
    }
    bowlers = {
        bowler_id: BowlerStatistics(
            bowler_id=bowler_id,
            legal_balls=bowler_balls.get(bowler_id, 0),
            overs=format_overs(bowler_balls.get(bowler_id, 0)),
            runs_conceded=bowler_runs.get(bowler_id, 0),
            wickets=bowler_wickets.get(bowler_id, 0),
            economy=(bowler_runs.get(bowler_id, 0) * 6 / bowler_balls[bowler_id])
            if bowler_balls.get(bowler_id, 0)
            else 0.0,
        )
        for bowler_id in bowler_ids
    }
    extras_model = ExtrasBreakdown(**extras)
    run_rate = state.total_runs * 6 / state.legal_balls if state.legal_balls else 0.0
    return InningsStatistics(
        total_runs=state.total_runs,
        wickets=state.wickets,
        legal_balls=state.legal_balls,
        overs=format_overs(state.legal_balls),
        run_rate=run_rate,
        batters=batters,
        bowlers=bowlers,
        extras=extras_model,
    )
