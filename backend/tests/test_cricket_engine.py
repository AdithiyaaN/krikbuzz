import pytest
from pydantic import ValidationError

from app.cricket import (
    CricketRuleError,
    DeliveryInput,
    DismissalType,
    InningsStatus,
    MatchState,
    WicketInput,
    calculate_statistics,
    format_overs,
    process_delivery,
    set_current_bowler,
)


def make_state(*, overs_limit: int = 20, target_runs: int | None = None, team_size: int = 11) -> MatchState:
    batters = tuple(f"bat{i}" for i in range(1, team_size + 1))
    return MatchState(
        match_id="match-test",
        innings_number=1,
        batting_team_id="team-bat",
        bowling_team_id="team-bowl",
        batting_order=batters,
        bowler_ids=("bowl1", "bowl2"),
        striker_id=batters[0],
        non_striker_id=batters[1],
        current_bowler_id="bowl1",
        overs_limit=overs_limit,
        target_runs=target_runs,
    )


def deliver(state: MatchState, **values: object) -> MatchState:
    return process_delivery(state, DeliveryInput(**values)).state


@pytest.mark.parametrize(
    ("runs", "expected_runs"),
    [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (6, 6)],
)
def test_basic_scoring(runs: int, expected_runs: int) -> None:
    state = make_state()
    result = process_delivery(state, DeliveryInput(batter_runs=runs))
    assert result.state.total_runs == expected_runs
    assert result.state.legal_balls == 1
    assert result.delivery.batter_runs == expected_runs


def test_wide_is_extra_and_does_not_count_as_legal_ball() -> None:
    state = make_state()
    result = process_delivery(state, DeliveryInput(wide_runs=1))
    assert result.state.total_runs == 1
    assert result.state.legal_balls == 0
    assert result.state.striker_id == "bat1"
    assert result.state.non_striker_id == "bat2"


def test_multiple_wides_count_completed_runs_for_rotation() -> None:
    state = make_state()
    result = process_delivery(state, DeliveryInput(wide_runs=4))
    assert result.state.total_runs == 4
    assert result.state.legal_balls == 0
    assert result.state.striker_id == "bat2"
    assert result.state.non_striker_id == "bat1"
    odd_wide = process_delivery(state, DeliveryInput(wide_runs=2)).state
    assert (odd_wide.striker_id, odd_wide.non_striker_id) == ("bat2", "bat1")


def test_no_ball_default_extra_and_batter_runs() -> None:
    state = make_state()
    result = process_delivery(state, DeliveryInput(is_no_ball=True, batter_runs=4))
    assert result.state.total_runs == 5
    assert result.state.legal_balls == 0
    assert result.delivery.no_ball_runs == 1
    assert result.state.striker_id == "bat1"


def test_no_ball_additional_completed_runs_and_rotation() -> None:
    state = make_state()
    result = process_delivery(state, DeliveryInput(is_no_ball=True, completed_runs=1))
    assert result.state.total_runs == 2
    assert result.state.striker_id == "bat2"
    assert result.delivery.no_ball_runs == 2


@pytest.mark.parametrize("extra_field", ["bye_runs", "leg_bye_runs"])
def test_byes_and_leg_byes_are_extras_and_legal(extra_field: str) -> None:
    state = make_state()
    result = process_delivery(state, DeliveryInput(**{extra_field: 3}))
    assert result.state.total_runs == 3
    assert result.state.legal_balls == 1
    assert (result.state.striker_id, result.state.non_striker_id) == ("bat2", "bat1")
    assert result.delivery.batter_runs == 0


def test_no_ball_can_include_byes() -> None:
    result = process_delivery(make_state(), DeliveryInput(is_no_ball=True, bye_runs=2))
    assert result.state.total_runs == 3
    assert result.delivery.no_ball_runs == 1
    assert result.delivery.bye_runs == 2


@pytest.mark.parametrize("kind", list(DismissalType))
def test_each_supported_dismissal(kind: DismissalType) -> None:
    state = make_state()
    result = process_delivery(
        state,
        DeliveryInput(wicket=WicketInput(dismissal=kind, dismissed_batter_id="bat1")),
    )
    assert result.state.wickets == 1
    assert "bat1" in result.state.dismissed_batter_ids
    assert result.state.striker_id == "bat3"
    assert calculate_statistics(result.state).bowlers["bowl1"].wickets == int(kind is not DismissalType.RUN_OUT)


def test_stumping_from_wide_is_supported() -> None:
    result = process_delivery(
        make_state(),
        DeliveryInput(wide_runs=1, wicket=WicketInput(dismissal=DismissalType.STUMPED, dismissed_batter_id="bat1")),
    )
    assert result.state.total_runs == 1
    assert result.state.wickets == 1
    assert result.state.legal_balls == 0


def test_no_ball_byes_charge_only_no_ball_extra_to_bowler() -> None:
    state = process_delivery(make_state(), DeliveryInput(is_no_ball=True, bye_runs=2)).state
    stats = calculate_statistics(state)
    assert stats.total_runs == 3
    assert stats.extras.no_balls == 1
    assert stats.extras.byes == 2
    assert stats.bowlers["bowl1"].runs_conceded == 1


@pytest.mark.parametrize(
    "values",
    [
        {"wide_runs": 1, "wicket": {"dismissal": "caught", "dismissed_batter_id": "bat1"}},
        {"is_no_ball": True, "wicket": {"dismissal": "bowled", "dismissed_batter_id": "bat1"}},
        {"wide_runs": 1, "is_no_ball": True},
        {"batter_runs": 1, "bye_runs": 1},
        {"bye_runs": 1, "leg_bye_runs": 1},
        {"batter_runs": 4, "wicket": {"dismissal": "caught", "dismissed_batter_id": "bat1"}},
    ],
)
def test_invalid_delivery_combinations_are_rejected(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        DeliveryInput.model_validate(values)


def test_run_out_can_dismiss_non_striker() -> None:
    result = process_delivery(
        make_state(),
        DeliveryInput(wicket=WicketInput(dismissal=DismissalType.RUN_OUT, dismissed_batter_id="bat2")),
    )
    assert result.state.striker_id == "bat1"
    assert result.state.non_striker_id == "bat3"


def test_odd_run_then_non_striker_run_out_uses_updated_end() -> None:
    result = process_delivery(
        make_state(),
        DeliveryInput(
            batter_runs=1,
            wicket=WicketInput(dismissal=DismissalType.RUN_OUT, dismissed_batter_id="bat2"),
        ),
    )
    assert result.state.striker_id == "bat3"
    assert result.state.non_striker_id == "bat1"


def test_non_run_out_cannot_dismiss_non_striker() -> None:
    with pytest.raises(CricketRuleError):
        process_delivery(
            make_state(),
            DeliveryInput(wicket=WicketInput(dismissal=DismissalType.BOWLED, dismissed_batter_id="bat2")),
        )


def test_six_legal_deliveries_complete_an_over_and_rotate_strike() -> None:
    state = make_state(overs_limit=2)
    for _ in range(5):
        state = deliver(state)
    final = process_delivery(state, DeliveryInput())
    assert final.over_completed is True
    assert final.state.legal_balls == 6
    assert final.state.current_over == 2
    assert final.state.ball_in_current_over == 0
    assert (final.state.striker_id, final.state.non_striker_id) == ("bat2", "bat1")


def test_wide_does_not_complete_over() -> None:
    state = make_state(overs_limit=2)
    for _ in range(5):
        state = deliver(state)
    wide = process_delivery(state, DeliveryInput(wide_runs=1))
    assert wide.over_completed is False
    assert wide.state.legal_balls == 5
    assert wide.state.ball_in_current_over == 5


def test_no_ball_does_not_complete_over() -> None:
    state = make_state(overs_limit=2)
    for _ in range(5):
        state = deliver(state)
    no_ball = process_delivery(state, DeliveryInput(is_no_ball=True))
    assert no_ball.over_completed is False
    assert no_ball.state.legal_balls == 5


def test_over_completes_after_six_legal_not_six_physical_deliveries() -> None:
    state = make_state(overs_limit=2)
    for delivery in [DeliveryInput(), DeliveryInput(wide_runs=1), DeliveryInput(), DeliveryInput(is_no_ball=True), DeliveryInput(), DeliveryInput()]:
        result = process_delivery(state, delivery)
        state = result.state
    assert state.legal_balls == 4
    assert state.current_over == 1
    assert state.status is InningsStatus.IN_PROGRESS


def test_over_completes_after_six_legal_deliveries_despite_extras() -> None:
    state = make_state(overs_limit=2)
    sequence = [
        DeliveryInput(),
        DeliveryInput(wide_runs=1),
        DeliveryInput(),
        DeliveryInput(is_no_ball=True),
        DeliveryInput(),
        DeliveryInput(),
        DeliveryInput(wide_runs=2),
        DeliveryInput(),
        DeliveryInput(),
    ]
    results = [process_delivery(state, sequence[0])]
    state = results[0].state
    for delivery in sequence[1:]:
        results.append(process_delivery(state, delivery))
        state = results[-1].state
    assert state.legal_balls == 6
    assert results[-1].over_completed is True
    assert state.current_over == 2


def test_odd_run_and_end_of_over_rotations_both_apply() -> None:
    state = make_state(overs_limit=2)
    for _ in range(5):
        state = deliver(state)
    result = process_delivery(state, DeliveryInput(batter_runs=1))
    assert (result.state.striker_id, result.state.non_striker_id) == ("bat1", "bat2")


def test_sixth_ball_with_wicket_rotates_incoming_batter_for_next_over() -> None:
    state = make_state(overs_limit=2)
    for _ in range(5):
        state = deliver(state)
    result = process_delivery(
        state,
        DeliveryInput(wicket=WicketInput(dismissal=DismissalType.BOWLED, dismissed_batter_id="bat1")),
    )
    assert result.over_completed is True
    assert result.state.striker_id == "bat2"
    assert result.state.non_striker_id == "bat3"


def test_bowler_changes_only_at_over_boundary() -> None:
    state = make_state(overs_limit=2)
    state = deliver(state)
    with pytest.raises(CricketRuleError):
        set_current_bowler(state, "bowl2")
    for _ in range(5):
        state = deliver(state)
    updated = set_current_bowler(state, "bowl2")
    assert updated.current_bowler_id == "bowl2"
    assert state.current_bowler_id == "bowl1"
    with pytest.raises(CricketRuleError):
        set_current_bowler(state, "unknown")


def test_bowler_cannot_change_after_illegal_ball_at_over_start() -> None:
    state = make_state(overs_limit=2)
    state = deliver(state, wide_runs=1)
    with pytest.raises(CricketRuleError):
        set_current_bowler(state, "bowl2")


def test_overs_limit_completes_innings() -> None:
    state = make_state(overs_limit=1)
    for _ in range(6):
        result = process_delivery(state, DeliveryInput())
        state = result.state
    assert state.status is InningsStatus.COMPLETED
    assert state.legal_balls == 6
    assert result.innings_completed is True


def test_all_out_uses_team_size_minus_one_wickets() -> None:
    state = make_state(team_size=3)
    state = deliver(state, wicket=WicketInput(dismissal=DismissalType.BOWLED, dismissed_batter_id="bat1"))
    assert state.wickets == 1
    assert state.status is InningsStatus.IN_PROGRESS
    state = deliver(state, wicket=WicketInput(dismissal=DismissalType.BOWLED, dismissed_batter_id="bat3"))
    assert state.wickets == 2
    assert state.status is InningsStatus.COMPLETED
    assert state.striker_id is None


def test_standard_eleven_player_innings_ends_at_ten_wickets() -> None:
    state = make_state(team_size=11)
    for _ in range(10):
        dismissed = state.striker_id
        assert dismissed is not None
        state = deliver(
            state,
            wicket=WicketInput(dismissal=DismissalType.BOWLED, dismissed_batter_id=dismissed),
        )
    assert state.wickets == 10
    assert state.status is InningsStatus.COMPLETED


def test_target_reached_completes_chasing_innings() -> None:
    result = process_delivery(make_state(target_runs=4), DeliveryInput(batter_runs=4))
    assert result.state.total_runs == 4
    assert result.state.status is InningsStatus.COMPLETED
    assert result.innings_completed is True


def test_cannot_process_after_innings_completion() -> None:
    completed = process_delivery(make_state(target_runs=1), DeliveryInput(batter_runs=1)).state
    with pytest.raises(CricketRuleError):
        process_delivery(completed, DeliveryInput())


def test_invalid_batter_and_bowler_references_are_rejected() -> None:
    with pytest.raises(CricketRuleError):
        process_delivery(
            make_state(),
            DeliveryInput(wicket=WicketInput(dismissal=DismissalType.RUN_OUT, dismissed_batter_id="unknown")),
        )
    with pytest.raises(ValidationError):
        MatchState.model_validate({**make_state().model_dump(), "current_bowler_id": "unknown"})


def test_rejected_delivery_does_not_mutate_original_state() -> None:
    state = make_state()
    original = state.model_dump(mode="json")
    with pytest.raises(CricketRuleError):
        process_delivery(
            state,
            DeliveryInput(wicket=WicketInput(dismissal=DismissalType.RUN_OUT, dismissed_batter_id="not-active")),
        )
    assert state.model_dump(mode="json") == original


def test_batter_bowler_extras_and_run_rate_statistics() -> None:
    state = make_state()
    deliveries = [
        DeliveryInput(batter_runs=4),
        DeliveryInput(wide_runs=3),
        DeliveryInput(is_no_ball=True, batter_runs=1),
        DeliveryInput(bye_runs=2),
        DeliveryInput(leg_bye_runs=1),
        DeliveryInput(wicket=WicketInput(dismissal=DismissalType.RUN_OUT, dismissed_batter_id="bat1")),
    ]
    for delivery in deliveries:
        state = process_delivery(state, delivery).state

    stats = calculate_statistics(state)
    batter = stats.batters["bat1"]
    bowler = stats.bowlers["bowl1"]
    assert stats.total_runs == 12
    assert stats.wickets == 1
    assert stats.legal_balls == 4
    assert batter.runs == 5
    assert batter.balls_faced == 3
    assert batter.fours == 1
    assert batter.strike_rate == pytest.approx(166.67, abs=0.01)
    assert bowler.legal_balls == 4
    assert bowler.runs_conceded == 9
    assert bowler.wickets == 0
    assert stats.extras.wides == 3
    assert stats.extras.no_balls == 1
    assert stats.extras.byes == 2
    assert stats.extras.leg_byes == 1
    assert stats.extras.total == 7
    assert stats.run_rate == 18.0


def test_overs_notation_and_zero_delivery_run_rate() -> None:
    assert format_overs(0) == "0.0"
    assert format_overs(8 * 6 + 4) == "8.4"
    stats = calculate_statistics(make_state())
    assert stats.run_rate == 0.0
    assert stats.batters["bat1"].strike_rate == 0.0
    assert stats.bowlers["bowl1"].economy == 0.0


def test_engine_is_deterministic() -> None:
    initial = make_state()
    inputs = [DeliveryInput(batter_runs=1), DeliveryInput(wide_runs=2), DeliveryInput(batter_runs=4)]
    first = initial
    second = initial
    for delivery in inputs:
        first = process_delivery(first, delivery).state
        second = process_delivery(second, delivery).state
    assert first.model_dump(mode="json") == second.model_dump(mode="json")
