import pytest
from fastapi.testclient import TestClient

from backend.app.db import build_engine
from backend.app.main import create_app
from backend.app.services.guard import (
    BusyError,
    DuplicateGuard,
    GuardConfig,
    InferenceLimiter,
    TokenBucketLimiter,
)
from backend.app.services.sentiment import CachedSentimentAnalyzer, LimitedSentimentAnalyzer
from backend.tests.conftest import ADMIN_NICKNAME, FakeSentimentAnalyzer
from backend.tests.helpers import auth_headers


class FakeClock:
    """테스트가 직접 시간을 흘려보내는 시계."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_client(
    guard: GuardConfig, clock: FakeClock, limiter_sentiment: CachedSentimentAnalyzer | None = None
) -> TestClient:
    sentiment = limiter_sentiment or CachedSentimentAnalyzer(FakeSentimentAnalyzer())
    app = create_app(
        engine=build_engine("sqlite://"), sentiment=sentiment, guard=guard, clock=clock
    )
    return TestClient(app)


# ---- 토큰 버킷 ----


def test_token_bucket_blocks_after_burst_and_refills() -> None:
    clock = FakeClock()
    limiter = TokenBucketLimiter(capacity=2, refill_per_second=1, clock=clock)

    assert limiter.acquire("a") == 0.0
    assert limiter.acquire("a") == 0.0
    wait = limiter.acquire("a")
    assert wait == pytest.approx(1.0)  # 토큰 1개가 차려면 1초

    clock.advance(1.0)
    assert limiter.acquire("a") == 0.0


def test_token_bucket_counts_each_client_separately() -> None:
    limiter = TokenBucketLimiter(capacity=1, refill_per_second=1, clock=FakeClock())

    assert limiter.acquire("a") == 0.0
    assert limiter.acquire("a") > 0
    assert limiter.acquire("b") == 0.0  # 다른 클라이언트는 영향 없음


# ---- 중복 차단 ----


def test_duplicate_guard_expires_and_can_be_released() -> None:
    clock = FakeClock()
    guard = DuplicateGuard(ttl_seconds=60, clock=clock)

    assert guard.claim("k") is True
    assert guard.claim("k") is False
    clock.advance(61)
    assert guard.claim("k") is True  # 시간이 지나면 다시 받는다

    guard.release("k")
    assert guard.claim("k") is True


# ---- 추론 동시 실행 제한 ----


def test_inference_limiter_rejects_when_full() -> None:
    limiter = InferenceLimiter(max_concurrent=1, wait_seconds=0)

    with limiter.slot(), pytest.raises(BusyError), limiter.slot():
        pass

    with limiter.slot():  # 자리를 반납하면 다시 쓸 수 있다
        pass


# ---- API 통합 ----


def test_api_returns_429_with_retry_after_for_flood() -> None:
    clock = FakeClock()
    guard = GuardConfig(write_burst=2, write_per_second=1)

    def movie(title: str) -> dict[str, object]:  # 같은 제목·개봉일 영화는 중복(409)이라 매번 다르게
        return {"title": title, "release_date": "2019-05-30", "genres": ["드라마"]}

    with make_client(guard, clock) as client:
        client.headers.update(auth_headers(client, ADMIN_NICKNAME))
        assert client.post("/api/v1/movies", json=movie("A")).status_code == 201
        assert client.post("/api/v1/movies", json=movie("B")).status_code == 201
        blocked = client.post("/api/v1/movies", json=movie("C"))
        assert blocked.status_code == 429
        assert blocked.headers["Retry-After"] == "1"

        # 읽기는 따로 센다: 쓰기가 막혀도 조회는 된다
        assert client.get("/api/v1/movies").status_code == 200
        # 다른 클라이언트는 영향을 받지 않는다
        other = client.post("/api/v1/movies", json=movie("D"), headers={"X-Client-Id": "other"})
        assert other.status_code == 201

        clock.advance(1.0)
        assert client.post("/api/v1/movies", json=movie("E")).status_code == 201


def test_health_and_docs_are_not_rate_limited() -> None:
    clock = FakeClock()
    guard = GuardConfig(read_burst=1, read_per_second=0.001)

    with make_client(guard, clock) as client:
        assert client.get("/api/v1/movies").status_code == 200
        assert client.get("/api/v1/movies").status_code == 429
        for _ in range(5):
            assert client.get("/health").status_code == 200


def test_duplicate_review_returns_409_then_allows_after_window() -> None:
    clock = FakeClock()
    guard = GuardConfig(duplicate_window_seconds=60)
    movie = {"title": "기생충", "release_date": "2019-05-30", "genres": ["드라마"]}
    review = {"movie_id": 1, "author_name": "민수", "content": "정말 좋았어요"}

    with make_client(guard, clock) as client:
        admin = auth_headers(client, ADMIN_NICKNAME)
        client.headers.update(auth_headers(client, "테스터"))
        client.post("/api/v1/movies", json=movie, headers=admin)
        assert client.post("/api/v1/reviews", json=review).status_code == 201
        assert client.post("/api/v1/reviews", json=review).status_code == 409
        # 내용이 다르면 새 리뷰
        other = {**review, "content": "다시 봐도 좋았어요"}
        assert client.post("/api/v1/reviews", json=other).status_code == 201

        clock.advance(61)
        assert client.post("/api/v1/reviews", json=review).status_code == 201


def test_failed_review_does_not_block_retry() -> None:
    clock = FakeClock()
    guard = GuardConfig()
    review = {"movie_id": 999, "author_name": "민수", "content": "정말 좋았어요"}

    with make_client(guard, clock) as client:
        admin = auth_headers(client, ADMIN_NICKNAME)
        client.headers.update(auth_headers(client, "테스터"))
        # 없는 영화(404)는 중복 기록을 남기지 않는다
        assert client.post("/api/v1/reviews", json=review).status_code == 404
        client.post(
            "/api/v1/movies",
            json={"title": "A", "release_date": "2020-01-01", "genres": ["드라마"]},
            headers=admin,
        )
        ok = {**review, "movie_id": 1}
        assert client.post("/api/v1/reviews", json=ok).status_code == 201


def test_api_returns_503_when_inference_slots_are_full() -> None:
    clock = FakeClock()
    limiter = InferenceLimiter(max_concurrent=1, wait_seconds=0)
    sentiment = CachedSentimentAnalyzer(LimitedSentimentAnalyzer(FakeSentimentAnalyzer(), limiter))

    with make_client(GuardConfig(), clock, sentiment) as client, limiter.slot():
        response = client.post("/api/v1/sentiment/analyze", json={"text": "정말 좋았어요"})
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "1"

    with make_client(GuardConfig(), clock, sentiment) as client:
        response = client.post("/api/v1/sentiment/analyze", json={"text": "정말 좋았어요"})
        assert response.status_code == 200


def test_cached_result_does_not_need_an_inference_slot() -> None:
    clock = FakeClock()
    limiter = InferenceLimiter(max_concurrent=1, wait_seconds=0)
    sentiment = CachedSentimentAnalyzer(LimitedSentimentAnalyzer(FakeSentimentAnalyzer(), limiter))
    sentiment.predict("정말 좋았어요")  # 캐시에 넣어 둔다

    with make_client(GuardConfig(), clock, sentiment) as client, limiter.slot():
        response = client.post("/api/v1/sentiment/analyze", json={"text": "정말 좋았어요"})
        assert response.status_code == 200
