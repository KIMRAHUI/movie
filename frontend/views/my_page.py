"""내 영화 페이지: 내가 담은 영화(보고싶어요) 목록."""

import streamlit as st

from frontend import auth
from frontend.api import ApiError, Movie
from frontend.format import escape_markdown, format_rating, format_year
from frontend.placeholder import POSTER_PLACEHOLDER
from frontend.session import get_api
from frontend.styles import CARD_CSS
from frontend.views import movie_detail

GRID_COLUMNS = 4
PAGE_CSS = f"<style>{CARD_CSS}</style>"


def remove_from_watchlist(movie_id: int) -> None:
    try:
        get_api().remove_watchlist(movie_id)
    except ApiError as exc:
        st.error(f"담기 취소 실패: {auth.error_text(exc)}")
        return
    st.toast("담기 목록에서 뺐어요.", icon=":material/bookmark_remove:")
    st.rerun()


def render_watchlist_card(movie: Movie) -> None:
    """담은 영화 카드. 상세 보기와 바로 담기 취소 버튼을 함께 둔다."""
    with st.container(border=True, key=f"card_watchlist_{movie['id']}", width="stretch"):
        st.image(movie["poster_url"] or POSTER_PLACEHOLDER, width="stretch")
        st.markdown(f"**{escape_markdown(movie['title'])}**")
        st.caption(format_year(movie["release_date"]) + " · " + (movie["director"] or "감독 미상"))
        st.write(format_rating(movie["rating"], movie["review_count"]))
        st.caption(" · ".join(movie["genres"]) or "장르 미상")
        st.button(
            "상세 보기",
            key=f"my_detail_{movie['id']}",
            on_click=movie_detail.open_detail,
            args=(movie["id"],),
            width="stretch",
        )
        if st.button(
            "담기 취소",
            key=f"my_unwatch_{movie['id']}",
            icon=":material/bookmark_remove:",
            type="tertiary",
            width="stretch",
        ):
            remove_from_watchlist(movie["id"])


def render_watchlist() -> None:
    try:
        movies = get_api().list_watchlist()
    except ApiError as exc:
        st.error(auth.error_text(exc))
        return
    if not movies:
        st.info("아직 담은 영화가 없어요. 영화 상세에서 '담기'를 눌러 보세요.")
        return
    st.caption(f"담은 영화 {len(movies)}편")
    for start in range(0, len(movies), GRID_COLUMNS):
        columns = st.columns(GRID_COLUMNS)
        for column, movie in zip(columns, movies[start : start + GRID_COLUMNS], strict=False):
            with column:
                render_watchlist_card(movie)


def render() -> None:
    detail_id = movie_detail.current_movie_id()
    if detail_id is not None:
        movie_detail.render(detail_id)
        return
    st.title("내 영화")
    st.html(PAGE_CSS, unsafe_allow_javascript=True)
    if auth.current_user() is None:
        auth.login_notice("내 영화는 로그인한 사람만 볼 수 있어요.")
        return
    render_watchlist()
