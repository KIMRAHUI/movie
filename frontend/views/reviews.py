"""리뷰 페이지: 리뷰를 쓰면 감성분석이 자동으로 실행되고, 최근 리뷰 10개를 보여 준다.

영화별·날짜별로 모아 볼 수 있고, 관리자는 리뷰를 신고 처리해 가릴 수 있다.
"""

from datetime import date

import streamlit as st

from frontend import auth
from frontend.api import ApiError, Movie, Review
from frontend.format import SENTIMENT_LABELS, escape_markdown, format_datetime, format_sentiment
from frontend.session import get_api
from frontend.views.search_input import search_input

MIN_CONTENT_LENGTH = 5  # 백엔드 검증과 같은 값
LATEST_LIMIT = 10


def show_sentiment_result(review: Review) -> None:
    """방금 등록한 리뷰의 감성분석 결과를 보여 준다."""
    sentiment = review["sentiment"]
    st.success("리뷰를 등록했고 감성분석이 끝났어요.")
    label_col, score_col, prob_col = st.columns(3)
    label_col.metric("감성", SENTIMENT_LABELS.get(sentiment["label"], sentiment["label"]))
    score_col.metric("점수 (0~10)", f"{sentiment['score']:.1f}")
    prob_col.metric("긍정 확률", f"{sentiment['positive_prob'] * 100:.1f}%")


def render_form(movies: list[Movie]) -> None:
    user = auth.current_user()
    if user is None:
        auth.login_notice("리뷰는 로그인한 사람만 쓸 수 있어요.")
        return
    with st.form("review_form", clear_on_submit=True):
        movie = st.selectbox(
            "영화 선택",
            movies,
            format_func=lambda item: f"{item['title']} (ID {item['id']})",
            key="review_movie",
        )
        content = st.text_area(
            f"리뷰 내용 · 작성자 {user['nickname']}", key="review_content", max_chars=1000
        )
        submitted = st.form_submit_button("리뷰 등록", type="primary")

    # 결과 자리를 폼 바로 아래에 항상 만들어 둔다. 결과가 생겼다 사라지면서 아래 요소가
    # 한 칸씩 밀리면, 화면을 다시 그리는 동안 옛 폼이 새 폼 밑에 흐릿하게 남아 보인다.
    result_slot = st.container()
    if not submitted:
        return
    with result_slot:
        submit_review(movie, content)


def submit_review(movie: Movie | None, content: str) -> None:
    if movie is None:
        st.error("영화를 선택해 주세요.")
        return
    if len(content.strip()) < MIN_CONTENT_LENGTH:
        st.error(f"리뷰는 {MIN_CONTENT_LENGTH}자 이상 써 주세요.")
        return
    try:
        review = get_api().create_review(movie["id"], content.strip())
    except ApiError as exc:
        st.error(auth.error_text(exc))
        return
    show_sentiment_result(review)


REMOVED_NOTICE = "신고로 삭제된 리뷰입니다."
FILTER_MOVIE_KEY = "review_filter_movie"
FILTER_DAY_KEY = "review_filter_day"
FILTER_QUERY_KEY = "review_filter_query"
SHOWN_KEY = "review_shown"


def remove_review(review_id: int) -> None:
    try:
        get_api().remove_review(review_id)
    except ApiError as exc:
        st.error(f"신고 처리 실패: {auth.error_text(exc)}")
        return
    st.toast("리뷰를 신고 처리했어요.", icon=":material/flag:")
    st.rerun()


def render_admin_report(review: Review) -> None:
    """관리자에게만 보이는 신고 버튼. 누르면 리뷰가 가려지고 평점에서도 빠지므로 한 번 더 묻는다."""
    if not auth.is_admin() or review["removed"]:
        return
    with st.popover(
        "신고",
        icon=":material/flag:",
        type="tertiary",
        key=f"review_report_pop_{review['id']}",
    ):
        st.caption("이 리뷰를 신고 처리할까요? 내용이 가려지고 영화 평점에서도 빠져요.")
        confirmed = st.button("신고 처리", key=f"review_report_{review['id']}", type="primary")
    if confirmed:
        remove_review(review["id"])


def render_review(review: Review) -> None:
    with st.container(border=True):
        meta = f"영화 ID {review['movie_id']} · {review['movie_title'] or '삭제된 영화'}"
        st.caption(f"{meta} · {format_datetime(review['created_at'])}")
        if review["removed"]:
            st.markdown(f":gray[{REMOVED_NOTICE}]")
            return
        st.write(escape_markdown(review["content"]))
        sentiment = review["sentiment"]
        result = format_sentiment(sentiment["label"], sentiment["score"])
        st.caption(f"{result}  ·  {review['author_name']}")
        render_admin_report(review)


def reset_shown() -> None:
    st.session_state[SHOWN_KEY] = LATEST_LIMIT


def render_filters(movies: list[Movie]) -> tuple[int | None, date | None, str]:
    query_col, movie_col, day_col = st.columns([3, 3, 2])
    with query_col:
        query = search_input(
            "영화 제목 검색",
            key=FILTER_QUERY_KEY,
            placeholder="제목 또는 초성 (예: ㄱㅅㅊ)",
            max_chars=50,
            on_change=reset_shown,
        )
    movie = movie_col.selectbox(
        "영화 선택",
        [None, *movies],
        format_func=lambda item: "전체 영화" if item is None else item["title"],
        key=FILTER_MOVIE_KEY,
        on_change=reset_shown,
    )
    day = day_col.date_input(
        "날짜 (한국 시간)",
        value=None,
        format="YYYY-MM-DD",
        key=FILTER_DAY_KEY,
        on_change=reset_shown,
    )
    return (movie["id"] if movie else None), day, query


def render_latest(movies: list[Movie]) -> None:
    """기본은 최신 리뷰 10개. 영화나 날짜를 고르면 그 조건의 리뷰를 최신순으로 보여 준다."""
    movie_id, day, query = render_filters(movies)
    shown = st.session_state.setdefault(SHOWN_KEY, LATEST_LIMIT)
    filtered = movie_id is not None or day is not None or bool(query.strip())
    try:
        reviews, total = get_api().list_reviews_filtered(movie_id, day, query, shown)
    except ApiError as exc:
        st.error(str(exc))
        return
    st.subheader(f"리뷰 {total}개" if filtered else f"최근 리뷰 {LATEST_LIMIT}개")
    if not reviews:
        st.info(
            "조건에 맞는 리뷰가 없어요."
            if filtered
            else "아직 리뷰가 없어요. 첫 리뷰를 남겨 보세요."
        )
        return
    for review in reviews:
        render_review(review)
    if total > len(reviews) and st.button("더 보기", key="review_more"):
        st.session_state[SHOWN_KEY] = shown + LATEST_LIMIT
        st.rerun()


def render() -> None:
    st.title("리뷰")
    try:
        movies = get_api().list_all_movies()
    except ApiError as exc:
        st.error(str(exc))
        return
    if not movies:
        st.info("먼저 '영화 추가'에서 영화를 등록해 주세요.")
        return
    st.subheader("리뷰 작성")
    render_form(movies)
    render_latest(movies)
