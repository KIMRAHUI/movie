"""영화 추가 페이지: 직접 입력하거나 TMDB에서 검색해 가져온다."""

from datetime import date
from typing import Any

import streamlit as st

from frontend import auth
from frontend.api import ApiError, TmdbItem
from frontend.format import escape_markdown, format_year
from frontend.session import get_api

GENRES = [
    "액션", "모험", "애니메이션", "코미디", "범죄", "다큐멘터리", "드라마", "가족", "판타지",
    "역사", "공포", "음악", "미스터리", "로맨스", "SF", "스릴러", "전쟁", "서부",
]  # fmt: skip
TMDB_RESULTS_KEY = "tmdb_results"


def render_manual_form() -> None:
    """미션 필수 입력: 제목, 개봉일, 감독, 장르, 포스터 URL."""
    with st.form("movie_form", clear_on_submit=True):
        title = st.text_input("제목 *", key="form_title", max_chars=200)
        release_date = st.date_input(
            "개봉일",
            value=None,
            min_value=date(1888, 1, 1),
            max_value=date(2100, 12, 31),
            key="form_release_date",
        )
        director = st.text_input("감독", key="form_director", max_chars=100)
        genres = st.multiselect(
            "장르 (목록에 없으면 직접 입력)", GENRES, accept_new_options=True, key="form_genres"
        )
        poster_url = st.text_input("포스터 URL", key="form_poster_url", placeholder="https://...")
        overview = st.text_area("줄거리", key="form_overview")
        submitted = st.form_submit_button("영화 등록", type="primary")

    if not submitted:
        return
    if not title.strip():
        st.error("제목을 입력해 주세요.")
        return
    payload: dict[str, Any] = {
        "title": title,
        "release_date": release_date.isoformat() if release_date else None,
        "director": director.strip() or None,
        "genres": genres,
        "poster_url": poster_url.strip() or None,
        "overview": overview.strip() or None,
    }
    try:
        movie = get_api().create_movie(payload)
    except ApiError as exc:
        st.error(auth.error_text(exc))
        return
    st.success(f"'{movie['title']}'을(를) 등록했습니다.")


def render_tmdb_result(item: TmdbItem) -> None:
    poster_col, info_col, button_col = st.columns([1, 4, 1], vertical_alignment="center")
    with poster_col:
        if item["poster_url"]:
            st.image(item["poster_url"], width=70)
    with info_col:
        st.markdown(f"**{escape_markdown(item['title'])}**")
        st.caption(format_year(item["release_date"]))
    with button_col:
        clicked = st.button("가져오기", key=f"import_{item['tmdb_id']}")
    if clicked:
        try:
            movie = get_api().import_tmdb(item["tmdb_id"])
        except ApiError as exc:
            st.error(auth.error_text(exc))
            return
        st.success(f"'{movie['title']}'을(를) 등록했습니다.")


def render_tmdb_search() -> None:
    with st.form("tmdb_search_form"):
        query = st.text_input("영화 제목", key="tmdb_query", placeholder="예: 기생충")
        searched = st.form_submit_button("TMDB에서 검색")

    if searched and query.strip():
        try:
            st.session_state[TMDB_RESULTS_KEY] = get_api().search_tmdb(query.strip())
        except ApiError as exc:
            st.session_state[TMDB_RESULTS_KEY] = None
            st.error(str(exc))

    results: list[TmdbItem] | None = st.session_state.get(TMDB_RESULTS_KEY)
    if results is None:
        return
    if not results:
        st.info("검색 결과가 없습니다.")
        return
    for item in results:
        render_tmdb_result(item)


CATEGORY_LABELS = {
    "popular": "인기 영화",
    "top_rated": "평점 높은 영화",
    "now_playing": "현재 상영작",
}


def render_bulk_import() -> None:
    """인기·평점·상영작이나 고른 장르의 인기 영화를 한꺼번에 등록한다."""
    st.subheader("한 번에 가져오기")
    with st.form("bulk_import_form"):
        genres = st.multiselect(
            "장르 (고르면 장르마다 인기 영화를 가져와요. 비워 두면 아래 종류를 써요)",
            GENRES,
            max_selections=5,
            key="bulk_genres",
        )
        category = st.selectbox(
            "종류",
            list(CATEGORY_LABELS),
            format_func=CATEGORY_LABELS.__getitem__,
            key="bulk_category",
        )
        count = st.slider("종류(장르)마다 가져올 편수", 1, 20, 10, key="bulk_count")
        submitted = st.form_submit_button("가져오기", type="primary")
    if not submitted:
        return
    try:
        with st.spinner("TMDB에서 영화를 가져오는 중이에요. 잠시만 기다려 주세요..."):
            result = get_api().import_bulk(category, genres, count)
    except ApiError as exc:
        st.error(auth.error_text(exc))
        return
    st.success(
        f"{len(result['imported'])}편을 등록했어요. "
        f"(이미 있거나 포스터가 없어 건너뜀 {result['skipped']}편, 실패 {result['failed']}편)"
    )
    if result["imported"]:
        st.caption(", ".join(escape_markdown(movie["title"]) for movie in result["imported"]))


def render() -> None:
    st.title("영화 추가")
    if auth.current_user() is None:
        auth.login_notice("영화는 로그인한 사람만 추가할 수 있어요.")
        return
    if not auth.is_admin():
        st.warning("관리자만 영화를 추가할 수 있어요.")
        return
    manual_tab, tmdb_tab = st.tabs(["직접 입력", "TMDB에서 가져오기"])
    with manual_tab:
        render_manual_form()
    with tmdb_tab:
        render_bulk_import()
        st.divider()
        st.subheader("제목으로 검색")
        render_tmdb_search()
        st.caption("영화 정보는 TMDB에서 제공합니다.")
