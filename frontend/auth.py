"""로그인 상태 관리: 사이드바 로그인·가입 화면, 새로고침해도 유지되는 로그인.

- 로그인하면 백엔드가 준 토큰을 세션(session_state)과 브라우저 쿠키에 둔다.
- 쿠키는 만료 시간을 주지 않은 '세션 쿠키'라서 브라우저를 닫으면 사라지고, 새로고침에는 남는다.
  Streamlit은 새로고침하면 session_state가 비므로, 시작할 때 쿠키를 읽어 로그인을 되살린다.
- 토큰 자체의 유효 시간은 백엔드가 정한다. 만료되면 401을 받고 로그인 상태를 지운다.
"""

import re
from typing import cast

import streamlit as st

from frontend.api import ApiError, AuthResult, User
from frontend.session import get_api

COOKIE_NAME = "cinemood_token"
USER_KEY = "auth_user"
IS_ADMIN_KEY = "is_admin"
RESTORED_KEY = "auth_restored"
COOKIE_OP_KEY = "auth_cookie_op"
LOGOUT_REDIRECT_KEY = "auth_logout_redirect"
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9._-]+")  # JWT에 쓰는 글자만 (스크립트에 넣어도 안전)
EXPIRED_MESSAGE = "로그인이 만료되었어요. 다시 로그인해 주세요."


def current_user() -> User | None:
    return cast("User | None", st.session_state.get(USER_KEY))


def is_admin() -> bool:
    """현재 로그인한 사용자가 관리자인지 돌려준다."""
    user = current_user()
    if user is None:
        return False
    return bool(st.session_state.get(IS_ADMIN_KEY, user.get("is_admin", False)))


def sign_in(result: AuthResult) -> None:
    get_api().token = result["access_token"]
    st.session_state[USER_KEY] = result["user"]
    st.session_state[IS_ADMIN_KEY] = bool(result["user"].get("is_admin", False))
    st.session_state[COOKIE_OP_KEY] = ("set", result["access_token"])


def sign_out() -> None:
    get_api().token = None
    st.session_state.pop(USER_KEY, None)
    st.session_state.pop(IS_ADMIN_KEY, None)
    st.session_state[COOKIE_OP_KEY] = ("clear", "")


def take_logout_redirect() -> bool:
    """로그아웃 직후 한 번만 True. 그때 화면을 영화 목록으로 돌려보낸다."""
    return bool(st.session_state.pop(LOGOUT_REDIRECT_KEY, False))


def error_text(exc: ApiError) -> str:
    """오류 문장. 로그인이 만료되어 거절당했으면 로그인 상태도 함께 지운다."""
    if exc.status_code == 401 and current_user() is not None:
        sign_out()
        return EXPIRED_MESSAGE
    return str(exc)


def login_notice(message: str) -> None:
    st.caption(f":blue-background[{message} 왼쪽 사이드바에서 로그인해 주세요.]")


def browser_cookie() -> str | None:
    """브라우저가 이번 접속에 실어 보낸 로그인 쿠키. 읽을 수 없는 환경이면 None."""
    try:
        value = st.context.cookies.get(COOKIE_NAME)
    except Exception:  # noqa: BLE001  (쿠키를 읽을 수 없는 환경)
        return None
    return value if isinstance(value, str) else None


def restore_login() -> None:
    """새로고침 직후 한 번만: 쿠키의 토큰이 아직 유효하면 로그인 상태를 되살린다."""
    if st.session_state.get(RESTORED_KEY):
        return
    st.session_state[RESTORED_KEY] = True
    token = browser_cookie()
    if not token:
        return
    api = get_api()
    if not TOKEN_PATTERN.fullmatch(token):  # 누가 쿠키를 직접 고친 경우. 서버에 보내지 않고 지운다
        st.session_state[COOKIE_OP_KEY] = ("clear", "")
        return
    api.token = token
    try:
        user = api.me()
    except ApiError:
        api.token = None
        st.session_state[COOKIE_OP_KEY] = ("clear", "")
        return
    st.session_state[USER_KEY] = user
    st.session_state[IS_ADMIN_KEY] = bool(user.get("is_admin", False))


def cookie_script(operation: str, token: str) -> str | None:
    """쿠키를 쓰거나 지우는 한 줄 스크립트. 토큰에 이상한 글자가 있으면 만들지 않는다."""
    if operation == "set" and TOKEN_PATTERN.fullmatch(token):
        value = f"{COOKIE_NAME}={token}; path=/; SameSite=Lax"
    elif operation == "clear":
        value = f"{COOKIE_NAME}=; path=/; SameSite=Lax; expires=Thu, 01 Jan 1970 00:00:00 GMT"
    else:
        return None
    secure = "if (location.protocol === 'https:') c += '; Secure';"
    return f"<script>{{ let c = '{value}'; {secure} document.cookie = c; }}</script>"


def apply_cookie_op() -> None:
    """로그인·로그아웃 직후 한 번, 브라우저 쿠키를 갱신하는 스크립트를 실행한다."""
    operation = st.session_state.pop(COOKIE_OP_KEY, None)
    if operation is None:
        return
    script = cookie_script(*operation)
    if script is not None:
        st.html(script, unsafe_allow_javascript=True)


def render_login_form() -> None:
    with st.form("login_form"):
        nickname = st.text_input("닉네임", key="login_nickname", max_chars=20)
        password = st.text_input("비밀번호", type="password", key="login_password", max_chars=64)
        submitted = st.form_submit_button("로그인", type="primary", width="stretch")
    if not submitted:
        return
    if not nickname.strip() or not password:
        st.error("닉네임과 비밀번호를 입력해 주세요.")
        return
    try:
        result = get_api().login(nickname.strip(), password)
    except ApiError as exc:
        st.error(str(exc))
        return
    sign_in(result)
    st.rerun()


def render_signup_form() -> None:
    with st.form("signup_form"):
        nickname = st.text_input(
            "닉네임", key="signup_nickname", max_chars=20, help="한글·영문·숫자·밑줄, 2~20자"
        )
        password = st.text_input(
            "비밀번호", type="password", key="signup_password", max_chars=64, help="8자 이상"
        )
        confirm = st.text_input(
            "비밀번호 확인", type="password", key="signup_confirm", max_chars=64
        )
        submitted = st.form_submit_button("가입하기", type="primary", width="stretch")
    if not submitted:
        return
    if password != confirm:
        st.error("비밀번호가 서로 달라요.")
        return
    try:
        result = get_api().signup(nickname.strip(), password)
    except ApiError as exc:
        st.error(str(exc))
        return
    sign_in(result)
    st.rerun()


def render_sidebar() -> None:
    """사이드바 맨 위: 로그인한 상태면 닉네임과 로그아웃, 아니면 로그인·가입 폼."""
    user = current_user()
    with st.sidebar:
        if user is None:
            with st.expander("로그인 / 회원가입", icon=":material/person:"):
                login_tab, signup_tab = st.tabs(["로그인", "회원가입"])
                with login_tab:
                    render_login_form()
                with signup_tab:
                    render_signup_form()
            return
        st.markdown(f":material/person: **{user['nickname']}** 님")
        if st.button("로그아웃", key="logout", icon=":material/logout:", width="stretch"):
            sign_out()
            st.session_state[LOGOUT_REDIRECT_KEY] = True
            st.rerun()
