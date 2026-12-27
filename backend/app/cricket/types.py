from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

BatterRuns = Literal[0, 1, 2, 3, 4, 6]


class InningsStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class DismissalType(StrEnum):
    BOWLED = "bowled"
    CAUGHT = "caught"
    LBW = "lbw"
    RUN_OUT = "run_out"
    STUMPED = "stumped"
    HIT_WICKET = "hit_wicket"


class WicketInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    dismissal: DismissalType
    dismissed_batter_id: str = Field(min_length=1)


class DeliveryInput(BaseModel):
    """One delivery. Extras are separate from batter runs.

    `wide_runs` includes the mandatory one-run wide penalty. For a no-ball,
    `no_ball_runs` defaults to the mandatory one-run penalty; batter and
    `completed_runs` are separate. Byes and leg-byes can accompany a no-ball.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    batter_runs: BatterRuns = 0
    wide_runs: int = Field(default=0, ge=0)
    is_no_ball: bool = False
    no_ball_runs: int | None = Field(default=None, ge=0)
    completed_runs: int = Field(default=0, ge=0)
    bye_runs: int = Field(default=0, ge=0)
    leg_bye_runs: int = Field(default=0, ge=0)
    wicket: WicketInput | None = None

    @model_validator(mode="after")
    def validate_delivery_combination(self) -> Self:
        is_wide = self.wide_runs > 0
        if is_wide and self.is_no_ball:
            raise ValueError("A delivery cannot be both a wide and a no-ball")
        if self.is_no_ball:
            if self.no_ball_runs not in (None, 1):
                raise ValueError("A no-ball includes exactly one mandatory no-ball extra")
        elif self.no_ball_runs not in (None, 0):
            raise ValueError("no_ball_runs is only valid on a no-ball")

        if self.bye_runs and self.leg_bye_runs:
            raise ValueError("A delivery cannot score both byes and leg-byes")
        if is_wide:
            if self.batter_runs or self.bye_runs or self.leg_bye_runs or self.completed_runs:
                raise ValueError("Wide runs must be represented only by wide_runs")
        elif self.bye_runs or self.leg_bye_runs:
            if self.batter_runs:
                raise ValueError("Batter runs cannot be combined with byes or leg-byes")
            if self.completed_runs:
                raise ValueError("Use bye_runs or leg_bye_runs for completed extras")
        elif not self.is_no_ball and self.completed_runs:
            raise ValueError("completed_runs is only valid on an illegal delivery")

        if self.batter_runs in (4, 6) and self.completed_runs:
            raise ValueError("A boundary cannot be combined with additional completed runs")

        if self.wicket is not None:
            kind = self.wicket.dismissal
            if is_wide and kind not in (DismissalType.RUN_OUT, DismissalType.STUMPED):
                raise ValueError("Only run-outs and stumpings are supported dismissals from a wide")
            if self.is_no_ball and kind is not DismissalType.RUN_OUT:
                raise ValueError("Only a run-out is supported as a dismissal from a no-ball")
            if kind in (
                DismissalType.BOWLED,
                DismissalType.CAUGHT,
                DismissalType.LBW,
                DismissalType.HIT_WICKET,
            ) and (self.batter_runs or self.completed_runs or self.bye_runs or self.leg_bye_runs):
                raise ValueError(f"{kind.value} cannot be combined with scored runs")
            if kind is DismissalType.STUMPED and is_wide and self.wide_runs != 1:
                raise ValueError("A stumping from a wide cannot include completed wide runs")
            if kind is DismissalType.STUMPED and (self.batter_runs or self.completed_runs):
                raise ValueError("A stumping cannot be combined with batter or running runs")
            if self.batter_runs in (4, 6):
                raise ValueError("A boundary cannot also result in a wicket")
        return self

    @property
    def is_legal(self) -> bool:
        return self.wide_runs == 0 and not self.is_no_ball

    @property
    def total_runs(self) -> int:
        if self.wide_runs:
            return self.wide_runs
        return (
            self.batter_runs
            + self.effective_no_ball_runs
            + self.completed_runs
            + self.bye_runs
            + self.leg_bye_runs
        )

    @property
    def effective_no_ball_runs(self) -> int:
        return (self.no_ball_runs if self.no_ball_runs is not None else 1) if self.is_no_ball else 0

    @property
    def completed_runs_for_rotation(self) -> int:
        if self.wide_runs:
            return self.wide_runs - 1
        if self.bye_runs or self.leg_bye_runs:
            return self.bye_runs + self.leg_bye_runs
        return self.batter_runs + self.completed_runs


class DeliveryRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    batter_id: str
    bowler_id: str
    batter_runs: int
    total_runs: int
    wide_runs: int = 0
    no_ball_runs: int = 0
    bye_runs: int = 0
    leg_bye_runs: int = 0
    is_legal: bool
    batter_faced: bool
    wicket: WicketInput | None = None


class MatchState(BaseModel):
    """Immutable state for one innings and one batting/bowling assignment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    match_id: str = Field(min_length=1)
    innings_number: int = Field(ge=1)
    batting_team_id: str = Field(min_length=1)
    bowling_team_id: str = Field(min_length=1)
    batting_order: tuple[str, ...] = Field(min_length=2)
    bowler_ids: tuple[str, ...] = Field(min_length=1)
    total_runs: int = Field(default=0, ge=0)
    wickets: int = Field(default=0, ge=0)
    legal_balls: int = Field(default=0, ge=0)
    striker_id: str | None
    non_striker_id: str | None
    current_bowler_id: str = Field(min_length=1)
    overs_limit: int = Field(gt=0)
    target_runs: int | None = Field(default=None, gt=0)
    status: InningsStatus = InningsStatus.IN_PROGRESS
    next_batter_index: int = Field(default=2, ge=2)
    dismissed_batter_ids: tuple[str, ...] = ()
    deliveries: tuple[DeliveryRecord, ...] = ()

    @model_validator(mode="after")
    def validate_consistency(self) -> Self:
        if self.batting_team_id == self.bowling_team_id:
            raise ValueError("Batting and bowling teams must differ")
        if len(set(self.batting_order)) != len(self.batting_order):
            raise ValueError("Batting order must contain unique batter IDs")
        if len(set(self.bowler_ids)) != len(self.bowler_ids):
            raise ValueError("Bowler IDs must be unique")
        if self.current_bowler_id not in self.bowler_ids:
            raise ValueError("Current bowler must belong to bowler_ids")
        active = [batter_id for batter_id in (self.striker_id, self.non_striker_id) if batter_id is not None]
        if len(active) != len(set(active)):
            raise ValueError("Striker and non-striker must differ")
        if any(batter_id not in self.batting_order for batter_id in active):
            raise ValueError("Active batters must belong to the batting order")
        if any(batter_id not in self.batting_order for batter_id in self.dismissed_batter_ids):
            raise ValueError("Dismissed batters must belong to the batting order")
        if len(set(self.dismissed_batter_ids)) != len(self.dismissed_batter_ids):
            raise ValueError("A batter cannot be dismissed more than once")
        if set(active) & set(self.dismissed_batter_ids):
            raise ValueError("A dismissed batter cannot be active")
        if self.status is InningsStatus.IN_PROGRESS and len(active) != 2:
            raise ValueError("An in-progress innings must have two active batters")
        if self.wickets != len(self.dismissed_batter_ids):
            raise ValueError("Wicket count must match dismissed batter IDs")
        if self.wickets > len(self.batting_order) - 1:
            raise ValueError("Wicket count cannot exceed the all-out limit")
        if self.next_batter_index > len(self.batting_order):
            raise ValueError("next_batter_index cannot exceed the batting order")
        if self.next_batter_index != min(2 + self.wickets, len(self.batting_order)):
            raise ValueError("next_batter_index must follow the batting order and wicket count")
        if self.total_runs != sum(delivery.total_runs for delivery in self.deliveries):
            raise ValueError("Total runs must equal persisted delivery results")
        if self.legal_balls != sum(delivery.is_legal for delivery in self.deliveries):
            raise ValueError("Legal-ball count must equal persisted delivery results")
        history_dismissals = tuple(
            delivery.wicket.dismissed_batter_id
            for delivery in self.deliveries
            if delivery.wicket is not None
        )
        if self.dismissed_batter_ids != history_dismissals:
            raise ValueError("Dismissed batter IDs must match delivery history")
        if any(delivery.batter_id not in self.batting_order for delivery in self.deliveries):
            raise ValueError("Delivery history contains an unknown batter")
        if any(delivery.bowler_id not in self.bowler_ids for delivery in self.deliveries):
            raise ValueError("Delivery history contains an unknown bowler")
        if self.status is InningsStatus.IN_PROGRESS:
            if self.legal_balls >= self.overs_limit * 6:
                raise ValueError("An innings at its overs limit must be completed")
            if self.wickets >= len(self.batting_order) - 1:
                raise ValueError("An all-out innings must be completed")
            if self.target_runs is not None and self.total_runs >= self.target_runs:
                raise ValueError("An innings that has reached its target must be completed")
        elif not (
            self.legal_balls >= self.overs_limit * 6
            or self.wickets >= len(self.batting_order) - 1
            or (self.target_runs is not None and self.total_runs >= self.target_runs)
        ):
            raise ValueError("A completed innings must reach its overs limit, all-out limit, or target")
        return self

    @property
    def current_over(self) -> int:
        return self.legal_balls // 6 + 1

    @property
    def ball_in_current_over(self) -> int:
        return self.legal_balls % 6


class DeliveryResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: MatchState
    delivery: DeliveryRecord
    over_completed: bool
    innings_completed: bool
