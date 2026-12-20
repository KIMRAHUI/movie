"""테스트 공용 픽스처. 매 테스트마다 빈 메모리 DB와 가짜 감성 분석기로 새 앱을 만든다."""

from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient

from backend.app.config import get_settings
from backend.app.db import build_engine
from backend.app.main import create_app
from backend.app.models import MovieCreate, SentimentResult
from backend.app.services.sentiment import CachedSentimentAnalyzer, to_result
from backend.app.services.tmdb import TmdbNotFoundError, TmdbSearchItem
from backend.tests.helpers import PASSWORD, auth_headers

DEFAULT_NICKNAME = "테스터"
ADMIN_NICKNAME = "관리자"


class FakeSentimentAnalyzer:
    """'좋'이 들어가면 긍정(0.9), 아니면 부정(0.1). 테스트 결과를 예측 가능하게 만든다."""

    model_version = "fake-v1"

    def predict(self, text: str) -> SentimentResult:
        return to_result(0.9 if "좋" in text else 0.1, self.model_version)


class FakeCatalog:
    """TMDB 대신 쓰는 가짜 영화 출처. 네트워크 없이 테스트한다."""

    PAGE_SIZE = 5

    def search(self, query: str) -> list[TmdbSearchItem]:
        return [TmdbSearchItem(tmdb_id=496243, title="기생충", release_date=date(2019, 5, 30))]

    def discover(
        self, category: str, genre: str | None = None, page: int = 1
    ) -> list[TmdbSearchItem]:
        """그룹(장르 또는 카테고리)마다 겹치지 않는 id를 한 페이지에 5편씩 돌려준다."""
        base = sum(ord(char) for char in (genre or category)) * 100 + (page - 1) * self.PAGE_SIZE
        return [
            TmdbSearchItem(
                tmdb_id=base + offset,
                title=f"{genre or category} {base + offset}",
                release_date=date(2020, 1, 1),
                poster_url="https://image.tmdb.org/t/p/w500/fake.jpg",
            )
            for offset in range(self.PAGE_SIZE)
        ]

    def get_trailer(self, tmdb_id: int) -> str | None:
        return "https://www.youtube.com/watch?v=abc123" if tmdb_id == 496243 else None

    def get_movie(self, tmdb_id: int) -> MovieCreate:
        if tmdb_id == 496243:
            return MovieCreate(
                title="기생충",
                release_date=date(2019, 5, 30),
                director="봉준호",
                genres=["드라마", "스릴러"],
                tmdb_id=496243,
            )
        if tmdb_id < 1000:
            raise TmdbNotFoundError(str(tmdb_id))
        return MovieCreate(
            title=f"영화 {tmdb_id}",
            release_date=date(2020, 1, 1),
            director="감독",
            genres=["드라마"],
            poster_url="https://image.tmdb.org/t/p/w500/fake.jpg",
            tmdb_id=tmdb_id,
        )


@pytest.fixture(autouse=True)
def admin_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """테스트마다 관리자 환경 변수를 설정하고 설정 캐시를 비운다."""
    monkeypatch.setenv("ADMIN_NICKNAMES", ADMIN_NICKNAME)
    monkeypatch.setenv("ADMIN_PASSWORD", PASSWORD)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def sentiment() -> CachedSentimentAnalyzer:
    return CachedSentimentAnalyzer(FakeSentimentAnalyzer())


@pytest.fixture
def client(sentiment: CachedSentimentAnalyzer) -> Iterator[TestClient]:
    app = create_app(engine=build_engine("sqlite://"), sentiment=sentiment, catalog=FakeCatalog())
    with TestClient(app) as test_client:  # with 를 써야 lifespan(테이블 생성)이 실행된다
        # 쓰기 API는 로그인이 필요하므로 기본으로 '테스터'로 로그인한 상태로 시작한다
        test_client.headers.update(auth_headers(test_client, DEFAULT_NICKNAME))
        yield test_client


@pytest.fixture
def admin_headers(client: TestClient) -> dict[str, str]:
    """관리자 계정으로 로그인한 Authorization 헤더."""
    return auth_headers(client, ADMIN_NICKNAME)


@pytest.fixture
def admin_client(sentiment: CachedSentimentAnalyzer) -> Iterator[TestClient]:
    """관리자로 로그인한 상태의 테스트 클라이언트."""
    app = create_app(engine=build_engine("sqlite://"), sentiment=sentiment, catalog=FakeCatalog())
    with TestClient(app) as test_client:
        test_client.headers.update(auth_headers(test_client, ADMIN_NICKNAME))
        yield test_client


@pytest.fixture
def movie_id(client: TestClient, admin_headers: dict[str, str]) -> int:
    """리뷰 테스트용 영화 한 편을 등록하고 id를 돌려준다."""
    response = client.post(
        "/api/v1/movies",
        json={"title": "기생충", "release_date": "2019-05-30", "genres": ["드라마"]},
        headers=admin_headers,
    )
    movie_id: int = response.json()["id"]
    return movie_id
