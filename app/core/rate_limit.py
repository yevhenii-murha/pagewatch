import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable

DEFAULT_MAX_KEYS = 10_000


class SlidingWindowLimiter:
    """In-memory sliding-window limiter: counts hits per key over the last window.

    The state lives in one process, so each API process has its own limits.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = DEFAULT_MAX_KEYS,
    ):
        self._clock = clock
        self._max_keys = max_keys
        # Ordered by last use, so the least recently used key is evicted first
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()

    def hit(self, key: str, limit: int, window_seconds: float) -> float | None:
        """Record a hit and return None, or return seconds to wait if over the limit.

        There is no await between the check and the record, so within one event
        loop two requests cannot both take the last free slot.
        """
        now = self._clock()
        hits = self._hits.get(key)
        if hits is None:
            hits = self._hits[key] = deque()
        else:
            self._hits.move_to_end(key)
        while hits and hits[0] <= now - window_seconds:
            hits.popleft()

        if len(hits) >= limit:
            # The oldest hit in the window frees the next slot
            return max(1, math.ceil(hits[0] + window_seconds - now))

        hits.append(now)
        # A flood from many addresses must not grow the process without bound.
        # Evicting forgets those keys' hits, which errs on the side of allowing.
        while len(self._hits) > self._max_keys:
            self._hits.popitem(last=False)
        return None

    def reset(self) -> None:
        self._hits.clear()

    def __len__(self) -> int:
        return len(self._hits)


# One limiter per process, shared by every endpoint
limiter = SlidingWindowLimiter()
