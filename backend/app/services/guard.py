"""
요청 폭주 방어.
- TokenBucketLimiter: 클라이언트별 요청 속도 제한 (토큰 버킷). 넘치면 429.
- DuplicateGuard: 같은 리뷰를 짧은 시간 안에 다시 보내는 연타를 막는다. 넘치면 409.
- InferenceLimiter: 감성 모델을 동시에 돌리는 개수를 제한한다. 넘치면 503.
시간은 clock 인자로 주입->  테스트에서 가짜 시계를 넣어 기다리지 않고 검증하기 위함
"""

import threading
import time
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from cachetools import LRUCache, TTLCache

Clock = Callable[[], float]


@dataclass(frozen=True)
class GuardConfig:
    read_burst: float = 60  # 읽기 요청: 한 번에 보낼 수 있는 최대 횟수
    read_per_second: float = 20  # 읽기 요청: 초당 회복되는 횟수
    write_burst: float = 10  # 쓰기 요청(POST·DELETE 등)
    write_per_second: float = 1
    duplicate_window_seconds: float = 60  # 같은 리뷰를 다시 받지 않는 시간
    max_concurrent_inference: int = 4  # 모델 추론 동시 실행 상한
    inference_wait_seconds: float = 2.0  # 자리가 날 때까지 기다리는 최대 시간


class BusyError(Exception):
    """모델 추론 자리가 없을 때 발생한다. API에서는 503으로 바뀐다."""

    def __init__(self, retry_after: int = 1) -> None:
        super().__init__("서버가 바쁩니다")
        self.retry_after = retry_after


class TokenBucketLimiter:
    """클라이언트마다 토큰 통을 하나씩 둔다. 요청 1건에 토큰 1개를 쓰고 시간이 지나면 채워진다.

    짧은 폭주(burst)는 통의 크기만큼 허용하고, 오래 이어지는 요청은 초당 회복량으로 제한한다.
    클라이언트 수가 늘어나도 메모리가 커지지 않도록 오래 안 쓴 통부터 버린다.
    """

    def __init__(
        self,
        capacity: float,
        refill_per_second: float,
        clock: Clock = time.monotonic,
        max_clients: int = 10_000,
    ) -> None:
        self.capacity = capacity
        self.refill_per_second = refill_per_second
        self._clock = clock
        self._buckets: LRUCache[str, tuple[float, float]] = LRUCache(maxsize=max_clients)
        self._lock = threading.Lock()

    def acquire(self, key: str) -> float:
        """허용되면 0.0, 막히면 다시 시도할 때까지 기다릴 초를 돌려준다."""
        now = self._clock()
        with self._lock:
            tokens, updated = self._buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - updated) * self.refill_per_second)
            if tokens >= 1:
                self._buckets[key] = (tokens - 1, now)
                return 0.0
            self._buckets[key] = (tokens, now)
            return (1 - tokens) / self.refill_per_second


class DuplicateGuard:
    """최근에 처리한 요청 키를 기억해 두고, 같은 키가 다시 오면 거절한다."""

    def __init__(
        self, ttl_seconds: float, clock: Clock = time.monotonic, max_keys: int = 10_000
    ) -> None:
        self._seen: TTLCache[Hashable, bool] = TTLCache(
            maxsize=max_keys, ttl=ttl_seconds, timer=clock
        )
        self._lock = threading.Lock()

    def claim(self, key: Hashable) -> bool:
        """처음 보는 키면 기록하고 True, 이미 있으면 False. 확인과 기록이 한 번에 일어난다."""
        with self._lock:
            if key in self._seen:
                return False
            self._seen[key] = True
            return True

    def release(self, key: Hashable) -> None:
        """처리에 실패했을 때 기록을 지워서 사용자가 바로 다시 시도할 수 있게 한다."""
        with self._lock:
            self._seen.pop(key, None)


class InferenceLimiter:
    """동시에 모델을 돌리는 요청 수를 제한한다. 자리가 안 나면 잠깐 기다리다가 포기한다."""

    def __init__(self, max_concurrent: int, wait_seconds: float) -> None:
        self.max_concurrent = max_concurrent
        self.wait_seconds = wait_seconds
        self._semaphore = threading.BoundedSemaphore(max_concurrent)

    @contextmanager
    def slot(self) -> Iterator[None]:
        if not self._semaphore.acquire(timeout=self.wait_seconds):
            raise BusyError
        try:
            yield
        finally:
            self._semaphore.release()
