from enum import StrEnum


class PredictionBucket(StrEnum):
    ZERO_TO_FIVE = "0-5"
    SIX_TO_TEN = "6-10"
    ELEVEN_PLUS = "11+"


BUCKET_ORDER = (
    PredictionBucket.ZERO_TO_FIVE,
    PredictionBucket.SIX_TO_TEN,
    PredictionBucket.ELEVEN_PLUS,
)


def bucket_for_runs(runs: int) -> PredictionBucket:
    if runs < 0:
        raise ValueError("Over runs cannot be negative")
    if runs <= 5:
        return PredictionBucket.ZERO_TO_FIVE
    if runs <= 10:
        return PredictionBucket.SIX_TO_TEN
    return PredictionBucket.ELEVEN_PLUS


def score_prediction(predicted: PredictionBucket | str, actual_runs: int) -> tuple[str, int]:
    predicted_bucket = PredictionBucket(predicted)
    actual_bucket = bucket_for_runs(actual_runs)
    distance = abs(BUCKET_ORDER.index(predicted_bucket) - BUCKET_ORDER.index(actual_bucket))
    if distance == 0:
        return "exact", 10
    if distance == 1:
        return "adjacent", 3
    return "non_adjacent", 0
