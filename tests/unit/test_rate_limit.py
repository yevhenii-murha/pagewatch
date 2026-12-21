import pytest

from app.api.deps import rate_limit
from app.core.rate_limit import SlidingWindowLimiter


class FakeClock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def limiter(clock):
    return SlidingWindowLimiter(clock=clock)


def test_allows_limit_then_rejects(limiter, clock):
    for _ in range(3):
        assert limiter.hit("k", 3, 60) is None
        clock.now += 1
    # The first hit was at 1000; at 1003 the window ends at 1060
    assert limiter.hit("k", 3, 60) == 57


def test_rejected_hits_are_not_recorded(limiter, clock):
    for _ in range(2):
        limiter.hit("k", 2, 60)
    for _ in range(5):
        assert limiter.hit("k", 2, 60) is not None
    clock.now += 60
    # Only the two allowed hits counted, so both slots are free again
    assert limiter.hit("k", 2, 60) is None
    assert limiter.hit("k", 2, 60) is None


def test_window_slides(limiter, clock):
    limiter.hit("k", 2, 60)  # at 1000
    clock.now += 30
    limiter.hit("k", 2, 60)  # at 1030
    assert limiter.hit("k", 2, 60) == 30

    clock.now += 30  # 1060: the first hit leaves the window
    assert limiter.hit("k", 2, 60) is None
    assert limiter.hit("k", 2, 60) == 30  # the 1030 hit frees a slot at 1090


@pytest.mark.parametrize(("elapsed", "expected"), [(59.9, 1), (59.0, 1), (0.5, 60)])
def test_retry_after_rounds_up_to_at_least_one(limiter, clock, elapsed, expected):
    limiter.hit("k", 1, 60)
    clock.now += elapsed
    assert limiter.hit("k", 1, 60) == expected


def test_keys_are_independent(limiter):
    assert limiter.hit("a", 1, 60) is None
    assert limiter.hit("a", 1, 60) is not None
    assert limiter.hit("b", 1, 60) is None


def test_key_count_is_capped(clock):
    limiter = SlidingWindowLimiter(clock=clock, max_keys=100)
    for i in range(1000):
        limiter.hit(f"ip-{i}", 5, 60)
    assert len(limiter) == 100


def test_least_recently_used_key_is_evicted(clock):
    limiter = SlidingWindowLimiter(clock=clock, max_keys=2)
    limiter.hit("old", 1, 60)
    limiter.hit("busy", 1, 60)
    limiter.hit("old", 1, 60)  # rejected, but still counts as recent use
    limiter.hit("new", 1, 60)  # evicts "busy"
    assert limiter.hit("old", 1, 60) is not None  # its hit is still remembered
    assert limiter.hit("busy", 1, 60) is None  # forgotten, so allowed again


def test_reset(limiter):
    limiter.hit("k", 1, 60)
    limiter.reset()
    assert len(limiter) == 0
    assert limiter.hit("k", 1, 60) is None


def test_unknown_limit_name_fails_early():
    with pytest.raises(ValueError, match="rate_limit_nope_attempts"):
        rate_limit("nope", by="ip")
