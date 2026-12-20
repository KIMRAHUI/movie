"""내 영화 페이지: 담은 영화(보고싶어요)와 내가 쓴 리뷰 모아보기."""

import streamlit as st

from frontend import auth
from frontend.api import ApiError, Movie, Review
from frontend.format import (
    escape_markdown,
    format_datetime,
    format_rating,
    format_sentiment,
    format_year,
)
from frontend.placeholder import POSTER_PLACEHOLDER
from frontend.session import get_api
from frontend.styles import CARD_CSS
from frontend.views import movie_detail

GRID_COLUMNS = 4
PAGE_CSS = f"<style>{CARD_CSS}</style>"
MY_REVIEWS_PAGE_KEY = "my_reviews_page"
MY_REVIEWS_PAGE_SIZE = 10
PAGER_WINDOW = 5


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


def go_to_review_page(page: int) -> None:
    st.session_state[MY_REVIEWS_PAGE_KEY] = page


def render_review_pager(page: int, pages: int) -> None:
    first = max(1, min(page - PAGER_WINDOW // 2, pages - PAGER_WINDOW + 1))
    numbers = range(first, min(pages, first + PAGER_WINDOW - 1) + 1)
    with st.container(horizontal=True, horizontal_alignment="center", gap="small"):
        st.button(
            "이전",
            key="my_rp_prev",
            icon=":material/chevron_left:",
            type="tertiary",
            disabled=page <= 1,
            on_click=go_to_review_page,
            args=(page - 1,),
        )
        for number in numbers:
            st.button(
                str(number),
                key=f"my_rp_{number}",
                type="primary" if number == page else "tertiary",
                on_click=go_to_review_page,
                args=(number,),
            )
        st.button(
            "다음",
            key="my_rp_next",
            icon=":material/chevron_right:",
            type="tertiary",
            disabled=page >= pages,
            on_click=go_to_review_page,
            args=(page + 1,),
        )


def render_my_review_card(review: Review) -> None:
    """내가 쓴 리뷰 한 건. 영화 제목을 누르면 상세로 이동하고, 수정·삭제 UI를 재사용한다."""
    with st.container(border=True):
        st.button(
            review["movie_title"] or "삭제된 영화",
            key=f"my_review_movie_{review['id']}",
            icon=":material/movie:",
            type="tertiary",
            on_click=movie_detail.open_detail,
            args=(review["movie_id"],),
        )
        if review["removed"]:
            st.caption(format_datetime(review["created_at"]))
            st.markdown(f":gray[{movie_detail.REMOVED_NOTICE}]")
            movie_detail.render_review_delete(review)
            return
        sentiment = review["sentiment"]
        result = format_sentiment(sentiment["label"], sentiment["score"])
        st.caption(
            f"{format_datetime(review['created_at'])} · {result} · 댓글 {review['comment_count']}개"
        )
        st.write(escape_markdown(review["content"]))
        with st.container(horizontal=True, gap="small"):
            movie_detail.render_review_edit(review)
            movie_detail.render_review_delete(review)


def render_my_reviews() -> None:
    page = st.session_state.get(MY_REVIEWS_PAGE_KEY, 1)
    try:
        my_reviews, total = get_api().list_my_reviews_page(page, MY_REVIEWS_PAGE_SIZE)
        pages = max(1, -(-total // MY_REVIEWS_PAGE_SIZE))
        if page > pages:
            page = pages
            st.session_state[MY_REVIEWS_PAGE_KEY] = page
            my_reviews, total = get_api().list_my_reviews_page(page, MY_REVIEWS_PAGE_SIZE)
    except ApiError as exc:
        st.error(auth.error_text(exc))
        return
    if total == 0:
        st.info("아직 작성한 리뷰가 없어요.")
        return
    st.caption(f"내가 쓴 리뷰 {total}개")
    for review in my_reviews:
        render_my_review_card(review)
    if pages > 1:
        render_review_pager(page, pages)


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
    watchlist_tab, reviews_tab = st.tabs(["담은 영화", "내가 쓴 리뷰"])
    with watchlist_tab:
        render_watchlist()
    with reviews_tab:
        render_my_reviews()
