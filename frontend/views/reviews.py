"""리뷰 페이지: 리뷰를 쓰면 감성분석이 자동으로 실행되고, 최근 리뷰 10개를 보여 준다."""

import streamlit as st

from frontend.api import ApiError, Movie, Review
from frontend.format import SENTIMENT_LABELS, escape_markdown, format_datetime, format_sentiment
from frontend.session import get_api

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
    with st.form("review_form", clear_on_submit=True):
        movie = st.selectbox(
            "영화 선택",
            movies,
            format_func=lambda item: f"{item['title']} (ID {item['id']})",
            key="review_movie",
        )
        author = st.text_input("작성자 이름", key="review_author", max_chars=50)
        content = st.text_area("리뷰 내용", key="review_content", max_chars=1000)
        submitted = st.form_submit_button("리뷰 등록", type="primary")

    if not submitted:
        return
    if movie is None or not author.strip():
        st.error("영화와 작성자 이름을 입력해 주세요.")
        return
    if len(content.strip()) < MIN_CONTENT_LENGTH:
        st.error(f"리뷰는 {MIN_CONTENT_LENGTH}자 이상 써 주세요.")
        return
    try:
        review = get_api().create_review(movie["id"], author.strip(), content.strip())
    except ApiError as exc:
        st.error(str(exc))
        return
    show_sentiment_result(review)


def render_review(review: Review) -> None:
    with st.container(border=True):
        meta = f"영화 ID {review['movie_id']} · {review['movie_title'] or '삭제된 영화'}"
        st.caption(f"{meta} · {format_datetime(review['created_at'])}")
        st.write(escape_markdown(review["content"]))
        sentiment = review["sentiment"]
        result = format_sentiment(sentiment["label"], sentiment["score"])
        st.caption(f"{result}  ·  {review['author_name']}")


def render_latest() -> None:
    st.subheader(f"최근 리뷰 {LATEST_LIMIT}개")
    try:
        reviews = get_api().list_reviews(LATEST_LIMIT)
    except ApiError as exc:
        st.error(str(exc))
        return
    if not reviews:
        st.info("아직 리뷰가 없어요. 첫 리뷰를 남겨 보세요.")
        return
    for review in reviews:
        render_review(review)


def render() -> None:
    st.title("리뷰")
    try:
        movies = get_api().list_movies()
    except ApiError as exc:
        st.error(str(exc))
        return
    if not movies:
        st.info("먼저 '영화 추가'에서 영화를 등록해 주세요.")
        return
    st.subheader("리뷰 작성")
    render_form(movies)
    render_latest()
