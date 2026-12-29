from app import simulator


class StopAfterWaits:
    def __init__(self, max_waits: int) -> None:
        self.max_waits = max_waits
        self.waits: list[float] = []

    def is_set(self) -> bool:
        return len(self.waits) >= self.max_waits

    def wait(self, timeout: float) -> bool:
        self.waits.append(timeout)
        return self.is_set()


def test_controller_lock_retries_with_bounded_exponential_backoff(monkeypatch) -> None:
    event = StopAfterWaits(max_waits=3)
    attempts = iter([None, None, object()])
    calls = 0

    def acquire(_engine):
        nonlocal calls
        calls += 1
        return next(attempts)

    monkeypatch.setattr(simulator, "_try_acquire_controller_lock", acquire)

    connection = simulator._acquire_controller_lock(object(), event)

    assert connection is not None
    assert calls == 3
    assert event.waits == [1.0, 2.0]


def test_controller_lock_retry_stops_cleanly_on_shutdown(monkeypatch) -> None:
    event = StopAfterWaits(max_waits=1)
    calls = 0

    def acquire(_engine):
        nonlocal calls
        calls += 1
        return None

    monkeypatch.setattr(simulator, "_try_acquire_controller_lock", acquire)

    connection = simulator._acquire_controller_lock(object(), event)

    assert connection is None
    assert calls == 1
    assert event.waits == [1.0]
