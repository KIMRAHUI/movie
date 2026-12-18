"""Streamlit 세션 단위로 백엔드 클라이언트를 만든다."""

import os
import uuid
from typing import cast

import streamlit as st

from frontend.api import ApiError, CineMoodApi

DEFAULT_API_URL = "http://127.0.0.1:8000"


CLIENT_ID_PARAM = "cid"


def get_client_id() -> str:
    """브라우저를 새로고침해도 '내 댓글'이 유지되도록 사용자 id를 주소(?cid=)에 담아 둔다.

    주소가 없는 새 접속이면 새로 만든다. 로그인이 없는 가벼운 방식이라 주소를 공유하면
    같은 사용자로 취급된다는 한계가 있다.
    """
    client_id = st.query_params.get(CLIENT_ID_PARAM)
    if not client_id:
        client_id = uuid.uuid4().hex[:12]
        st.query_params[CLIENT_ID_PARAM] = client_id
    return str(client_id)


def get_api() -> CineMoodApi:
    """세션마다 하나만 만든다. 사용자 id를 X-Client-Id로 보내서 백엔드가 요청을 센다."""
    api = st.session_state.get("api")
    if api is None:
        base_url = os.environ.get("API_BASE_URL", DEFAULT_API_URL)
        api = CineMoodApi(base_url, client_id=get_client_id())
        st.session_state["api"] = api
    return cast(CineMoodApi, api)


def keep_client_id() -> None:
    """페이지를 옮기면 Streamlit이 주소의 쿼리를 비우므로, 매 실행마다 내 id를 다시 적어 둔다."""
    st.query_params[CLIENT_ID_PARAM] = get_api().client_id


def show_backend_status() -> None:
    """사이드바에 백엔드 연결 상태와 감성 모델 버전을 보여 준다."""
    try:
        health = get_api().health()
    except ApiError as exc:
        st.sidebar.error(str(exc))
        return
    st.sidebar.caption(f"백엔드 연결됨 · 모델 {health.get('model_version') or '로딩 전'}")
