from streamlit.testing.v1 import AppTest

from frontend.api import CineMoodApi

REVIEW_PAGE = "from frontend.views import reviews\nreviews.render()"


def run_page(api: CineMoodApi) -> AppTest:
    app = AppTest.from_string(REVIEW_PAGE)
    app.session_state["api"] = api
    return app.run()


def add_movie(api: CineMoodApi, title: str = "기생충") -> int:
    return api.create_movie({"title": title, "release_date": "2019-05-30", "genres": []})["id"]


def test_page_asks_to_add_a_movie_first(api: CineMoodApi) -> None:
    app = run_page(api)

    assert not app.exception
    assert any("먼저 '영화 추가'" in info.value for info in app.info)


def test_submit_review_shows_sentiment_and_appears_in_latest(api: CineMoodApi) -> None:
    add_movie(api)
    app = run_page(api)

    app.text_input(key="review_author").input("민수")
    app.text_area(key="review_content").input("정말 좋았어요 다시 보고 싶어요")
    app.button[0].click()
    app.run()

    assert not app.exception
    assert any("감성분석이 끝났어요" in success.value for success in app.success)
    assert [metric.value for metric in app.metric] == ["긍정", "9.0", "90.0%"]
    captions = [caption.value for caption in app.caption]
    assert any("영화 ID 1 · 기생충" in text for text in captions)
    assert any("긍정 · 9.0점" in text and "민수" in text for text in captions)


def test_short_review_is_rejected_before_calling_backend(api: CineMoodApi) -> None:
    add_movie(api)
    app = run_page(api)

    app.text_input(key="review_author").input("민수")
    app.text_area(key="review_content").input("좋아")
    app.button[0].click()
    app.run()

    assert any("5자 이상" in error.value for error in app.error)
    assert api.list_reviews() == []


def test_review_requires_author(api: CineMoodApi) -> None:
    add_movie(api)
    app = run_page(api)

    app.text_area(key="review_content").input("정말 좋았어요 최고예요")
    app.button[0].click()
    app.run()

    assert any("작성자 이름" in error.value for error in app.error)


def test_latest_list_shows_only_ten_newest_reviews(api: CineMoodApi) -> None:
    movie_id = add_movie(api)
    for number in range(12):
        api.create_review(movie_id, "민수", f"{number}번째 리뷰입니다 좋았어요")

    app = run_page(api)

    assert any("최근 리뷰 10개" in sub.value for sub in app.subheader)
    contents = [text.value for text in app.markdown if "번째 리뷰입니다" in text.value]
    assert contents == [f"{number}번째 리뷰입니다 좋았어요" for number in range(11, 1, -1)]
