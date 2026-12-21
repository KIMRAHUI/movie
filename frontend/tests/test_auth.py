"""로그인·가입 화면과 새로고침 후 로그인 유지."""

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from frontend import auth
from frontend.api import CineMoodApi
from frontend.tests.conftest import ApiFactory

SIDEBAR_PAGE = """
from frontend import auth
auth.restore_login()
auth.render_sidebar()
auth.apply_cookie_op()
"""


def run_sidebar(api: CineMoodApi) -> AppTest:
    app = AppTest.from_string(SIDEBAR_PAGE)
    app.session_state["api"] = api
    return app.run()


def test_api_sends_bearer_token_after_login() -> None:
    seen: dict[str, str | None] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=[])

    client = httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))
    api = CineMoodApi("http://test", client_id="abc", client=client)

    api.list_movies()
    assert seen["auth"] is None
    api.token = "abc.def.ghi"  # noqa: S105
    api.list_movies()
    assert seen["auth"] == "Bearer abc.def.ghi"


def test_visitor_sees_login_and_signup_forms(anonymous_api: CineMoodApi) -> None:
    app = run_sidebar(anonymous_api)

    assert not app.exception
    assert [tab.label for tab in app.tabs] == ["로그인", "회원가입"]
    assert auth.USER_KEY not in app.session_state


def test_signup_logs_in_and_shows_nickname_and_logout(anonymous_api: CineMoodApi) -> None:
    app = run_sidebar(anonymous_api)

    app.text_input(key="signup_nickname").input("영화광")
    app.text_input(key="signup_password").input("pass1234")
    app.text_input(key="signup_confirm").input("pass1234")
    next(b for b in app.button if b.label == "가입하기").click()
    app.run()

    assert not app.exception
    assert app.session_state[auth.USER_KEY]["nickname"] == "영화광"
    assert anonymous_api.token is not None
    assert "logout" in [b.key for b in app.button]
    assert any("영화광" in md.value for md in app.markdown)


def test_signup_rejects_different_confirmation(anonymous_api: CineMoodApi) -> None:
    app = run_sidebar(anonymous_api)

    app.text_input(key="signup_nickname").input("영화광")
    app.text_input(key="signup_password").input("pass1234")
    app.text_input(key="signup_confirm").input("pass9999")
    next(b for b in app.button if b.label == "가입하기").click()
    app.run()

    assert any("서로 달라요" in error.value for error in app.error)
    assert anonymous_api.token is None


def test_login_with_wrong_password_shows_message(
    make_api: ApiFactory, anonymous_api: CineMoodApi
) -> None:
    make_api("영화광")
    app = run_sidebar(anonymous_api)

    app.text_input(key="login_nickname").input("영화광")
    app.text_input(key="login_password").input("틀린비밀번호")
    next(b for b in app.button if b.label == "로그인").click()
    app.run()

    assert any("올바르지 않습니다" in error.value for error in app.error)
    assert anonymous_api.token is None


def test_login_then_logout(make_api: ApiFactory, anonymous_api: CineMoodApi) -> None:
    make_api("영화광")
    app = run_sidebar(anonymous_api)

    app.text_input(key="login_nickname").input("영화광")
    app.text_input(key="login_password").input("pass1234")
    next(b for b in app.button if b.label == "로그인").click()
    app.run()
    assert app.session_state[auth.USER_KEY]["nickname"] == "영화광"

    app.button(key="logout").click()
    app.run()

    assert auth.USER_KEY not in app.session_state
    assert anonymous_api.token is None
    assert [tab.label for tab in app.tabs] == ["로그인", "회원가입"]
    assert app.session_state[auth.LOGOUT_REDIRECT_KEY]  # 영화 목록으로 보내라는 표시


def test_refresh_restores_login_from_cookie(
    monkeypatch: pytest.MonkeyPatch, make_api: ApiFactory, anonymous_api: CineMoodApi
) -> None:
    token = make_api("영화광").token
    monkeypatch.setattr(auth, "browser_cookie", lambda: token)

    app = run_sidebar(anonymous_api)  # 새로고침: 세션은 비었고 쿠키만 남은 상태

    assert not app.exception
    assert app.session_state[auth.USER_KEY]["nickname"] == "영화광"
    assert "logout" in [b.key for b in app.button]


def test_invalid_cookie_is_ignored_and_cleared(
    monkeypatch: pytest.MonkeyPatch, anonymous_api: CineMoodApi
) -> None:
    monkeypatch.setattr(auth, "browser_cookie", lambda: "만료되었거나.틀린.토큰")

    app = run_sidebar(anonymous_api)

    assert not app.exception
    assert auth.USER_KEY not in app.session_state
    assert anonymous_api.token is None


def test_cookie_script_is_a_session_cookie_and_rejects_odd_tokens() -> None:
    script = auth.cookie_script("set", "abc.def-ghi_123")

    assert script is not None
    assert "cinemood_token=abc.def-ghi_123" in script
    assert "expires" not in script  # 만료 시간이 없으면 브라우저를 닫을 때 사라진다
    assert auth.cookie_script("set", "x'; alert(1); '") is None
    clear = auth.cookie_script("clear", "")
    assert clear is not None
    assert "1970" in clear
    assert auth.cookie_script("other", "x") is None


def test_expired_token_clears_login_and_explains(
    make_api: ApiFactory, anonymous_api: CineMoodApi
) -> None:
    app = AppTest.from_string(
        "from frontend import auth\nfrom frontend.api import ApiError\n"
        "import streamlit as st\n"
        "st.write(auth.error_text(ApiError('x', 401)))"
    )
    api = make_api("영화광")
    app.session_state["api"] = api
    app.session_state["auth_user"] = api.me()
    app.run()

    assert auth.EXPIRED_MESSAGE in [md.value for md in app.markdown]
    assert auth.USER_KEY not in app.session_state
    assert api.token is None


def test_admin_login_sets_is_admin_and_logout_clears_it(anonymous_api: CineMoodApi) -> None:
    app = run_sidebar(anonymous_api)

    app.text_input(key="login_nickname").input("관리자")
    app.text_input(key="login_password").input("pass1234")
    next(b for b in app.button if b.label == "로그인").click()
    app.run()

    assert app.session_state[auth.IS_ADMIN_KEY] is True

    app.button(key="logout").click()
    app.run()

    assert auth.IS_ADMIN_KEY not in app.session_state
