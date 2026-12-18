"""화면 테스트 공용 픽스처. 진짜 백엔드(메모리 DB + 가짜 모델·TMDB)를 TestClient로 연결한다."""

from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.db import build_engine
from backend.app.main import create_app
from backend.app.services.sentiment import CachedSentimentAnalyzer
from backend.tests.conftest import FakeCatalog, FakeSentimentAnalyzer
from frontend.api import CineMoodApi


@pytest.fixture
def backend() -> Iterator[TestClient]:
    app = create_app(
        engine=build_engine("sqlite://"),
        sentiment=CachedSentimentAnalyzer(FakeSentimentAnalyzer()),
        catalog=FakeCatalog(),
        seed_demo=False,
    )
    with TestClient(app) as client:
        yield client


ApiFactory = Callable[[str], CineMoodApi]


@pytest.fixture
def make_api(backend: TestClient) -> ApiFactory:
    """사용자(X-Client-Id)마다 백엔드 앱에 직접 연결된 클라이언트를 만든다. 전송 계층은 가짜다."""

    def forward(request: httpx.Request) -> httpx.Response:
        response = backend.request(
            request.method,
            request.url.raw_path.decode(),
            headers=dict(request.headers),
            content=request.content,
        )
        return httpx.Response(
            response.status_code,
            headers={
                "content-type": response.headers.get("content-type", "application/json"),
                "x-total-count": response.headers.get("x-total-count", "0"),
            },
            content=response.content,
        )

    def build(client_id: str) -> CineMoodApi:
        client = httpx.Client(base_url="http://testserver", transport=httpx.MockTransport(forward))
        return CineMoodApi("http://testserver", client_id=client_id, client=client)

    return build


@pytest.fixture
def api(make_api: ApiFactory) -> CineMoodApi:
    return make_api("test-session")
