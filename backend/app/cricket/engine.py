from app.cricket.types import (
    DeliveryInput,
    DeliveryRecord,
    DeliveryResult,
    DismissalType,
    InningsStatus,
    MatchState,
)


class CricketRuleError(ValueError):
    """A validly shaped delivery is illegal for the current match state."""


def set_current_bowler(state: MatchState, bowler_id: str) -> MatchState:
    """Select a bowler at an over boundary without mutating the state."""
    if state.status is not InningsStatus.IN_PROGRESS:
        raise CricketRuleError("Cannot change bowler after the innings is complete")
    at_boundary = not state.deliveries or (
        state.legal_balls > 0
        and state.legal_balls % 6 == 0
        and state.deliveries[-1].is_legal
    )
    if not at_boundary:
        raise CricketRuleError("Bowler can only change at an over boundary")
    if bowler_id not in state.bowler_ids:
        raise CricketRuleError("Bowler must belong to bowler_ids")
    state_data = state.model_dump(mode="python")
    state_data["current_bowler_id"] = bowler_id
    return MatchState.model_validate(state_data)


def _validate_wicket(state: MatchState, delivery: DeliveryInput) -> None:
    wicket = delivery.wicket
    if wicket is None:
        return
    active_ids = {state.striker_id, state.non_striker_id}
    if wicket.dismissed_batter_id not in active_ids:
        raise CricketRuleError("Dismissed batter must be the striker or non-striker")
    if wicket.dismissal is not DismissalType.RUN_OUT and wicket.dismissed_batter_id != state.striker_id:
        raise CricketRuleError("Only a run-out may dismiss the non-striker")


def process_delivery(state: MatchState, delivery: DeliveryInput | dict[str, object]) -> DeliveryResult:
    """Apply one validated delivery without mutating the supplied state."""
    if state.status is not InningsStatus.IN_PROGRESS:
        raise CricketRuleError("Cannot process a delivery after the innings is complete")
    if not isinstance(delivery, DeliveryInput):
        delivery = DeliveryInput.model_validate(delivery)

    _validate_wicket(state, delivery)
    initial_striker = state.striker_id
    initial_non_striker = state.non_striker_id
    if initial_striker is None or initial_non_striker is None:
        raise CricketRuleError("An in-progress innings must have two active batters")

    record = DeliveryRecord(
        batter_id=initial_striker,
        bowler_id=state.current_bowler_id,
        batter_runs=delivery.batter_runs,
        total_runs=delivery.total_runs,
        wide_runs=delivery.wide_runs,
        no_ball_runs=delivery.effective_no_ball_runs + (delivery.completed_runs if delivery.is_no_ball else 0),
        bye_runs=delivery.bye_runs,
        leg_bye_runs=delivery.leg_bye_runs,
        is_legal=delivery.is_legal,
        batter_faced=delivery.wide_runs == 0,
        wicket=delivery.wicket,
    )

    striker = initial_striker
    non_striker = initial_non_striker
    if delivery.completed_runs_for_rotation % 2:
        striker, non_striker = non_striker, striker

    dismissed_ids = list(state.dismissed_batter_ids)
    next_batter_index = state.next_batter_index
    wickets = state.wickets
    if delivery.wicket is not None:
        dismissed_id = delivery.wicket.dismissed_batter_id
        if dismissed_id not in (striker, non_striker):
            raise CricketRuleError("Dismissed batter is no longer at either end")
        wickets += 1
        dismissed_ids.append(dismissed_id)
        incoming_batter: str | None = None
        if next_batter_index < len(state.batting_order):
            incoming_batter = state.batting_order[next_batter_index]
            next_batter_index += 1
        if dismissed_id == striker:
            striker = incoming_batter
        else:
            non_striker = incoming_batter

    legal_balls = state.legal_balls + int(delivery.is_legal)
    over_completed = delivery.is_legal and legal_balls % 6 == 0
    if over_completed and striker is not None and non_striker is not None:
        striker, non_striker = non_striker, striker

    total_runs = state.total_runs + delivery.total_runs
    all_out = wickets >= len(state.batting_order) - 1
    overs_finished = legal_balls >= state.overs_limit * 6
    target_reached = state.target_runs is not None and total_runs >= state.target_runs
    innings_completed = all_out or overs_finished or target_reached

    next_state_data = state.model_dump(mode="python")
    next_state_data.update(
        total_runs=total_runs,
        wickets=wickets,
        legal_balls=legal_balls,
        striker_id=striker,
        non_striker_id=non_striker,
        next_batter_index=next_batter_index,
        dismissed_batter_ids=tuple(dismissed_ids),
        deliveries=(*state.deliveries, record),
        status=InningsStatus.COMPLETED if innings_completed else InningsStatus.IN_PROGRESS,
    )
    next_state = MatchState.model_validate(next_state_data)
    return DeliveryResult(
        state=next_state,
        delivery=record,
        over_completed=over_completed,
        innings_completed=innings_completed,
    )
