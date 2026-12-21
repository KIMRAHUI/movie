"""화면 테스트 공용 픽스처. 진짜 백엔드(메모리 DB + 가짜 모델·TMDB)를 TestClient로 연결한다."""

from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
import streamlit as st
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.app.config import get_settings
from backend.app.db import build_engine
from backend.app.main import create_app
from backend.app.services.sentiment import CachedSentimentAnalyzer
from backend.tests.conftest import FakeCatalog, FakeSentimentAnalyzer
from frontend.api import ApiError, CineMoodApi
from frontend.views import search_input as search_input_module

PASSWORD = "pass1234"
DEFAULT_NICKNAME = "테스터"
ADMIN_NICKNAME = "관리자"
ApiFactory = Callable[..., CineMoodApi]


@pytest.fixture(autouse=True)
def admin_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """테스트마다 관리자 환경 변수를 설정하고 설정 캐시를 비운다."""
    monkeypatch.setenv("ADMIN_NICKNAMES", ADMIN_NICKNAME)
    monkeypatch.setenv("ADMIN_PASSWORD", PASSWORD)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def fake_keyup_in_apptest(monkeypatch: pytest.MonkeyPatch) -> None:
    """AppTest는 커스텀 컴포넌트(st_keyup)를 못 다루므로 테스트에서는 st.text_input으로 바꾼다."""

    def as_text_input(
        label: str,
        *,
        debounce: int | None = None,
        **kwargs: Any,
    ) -> str:
        _ = debounce
        return str(st.text_input(label, **kwargs))

    monkeypatch.setattr(search_input_module, "st_keyup", as_text_input)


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


def attach(app: AppTest, api: CineMoodApi) -> AppTest:
    """AppTest 세션에 백엔드 클라이언트를 넣는다. 로그인한 클라이언트면 화면 상태도 맞춰 준다."""
    app.session_state["api"] = api
    if api.token:
        user = api.me()
        app.session_state["auth_user"] = user
        app.session_state["is_admin"] = bool(user["is_admin"])
    app.session_state["auth_restored"] = True  # 쿠키로 로그인을 되살리는 단계는 건너뛴다
    return app


@pytest.fixture
def make_api(backend: TestClient) -> ApiFactory:
    """사용자마다 백엔드 앱에 직접 연결된 클라이언트를 만든다. 전송 계층은 가짜다.

    nickname을 주면 그 닉네임으로 가입(이미 있으면 로그인)한 상태의 클라이언트를 돌려주고,
    주지 않으면 로그인하지 않은 방문자다.
    """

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

    def build(nickname: str | None = None) -> CineMoodApi:
        client = httpx.Client(base_url="http://testserver", transport=httpx.MockTransport(forward))
        client_id = nickname.encode().hex()[:12] if nickname else "anonymous"  # 헤더는 ASCII만
        api = CineMoodApi("http://testserver", client_id=client_id, client=client)
        if nickname is not None:
            try:
                result = api.signup(nickname, PASSWORD)
            except ApiError:  # 이미 가입한 닉네임
                result = api.login(nickname, PASSWORD)
            api.token = result["access_token"]
        return api

    return build


@pytest.fixture
def api(make_api: ApiFactory) -> CineMoodApi:
    """'테스터'로 로그인한 일반 사용자 클라이언트."""
    return make_api(DEFAULT_NICKNAME)


@pytest.fixture
def admin_api(make_api: ApiFactory) -> CineMoodApi:
    """관리자로 로그인한 클라이언트."""
    return make_api(ADMIN_NICKNAME)


@pytest.fixture
def anonymous_api(make_api: ApiFactory) -> CineMoodApi:
    """로그인하지 않은 방문자."""
    return make_api()
