from datetime import datetime, timedelta

from streamlit.testing.v1 import AppTest

from frontend.api import CineMoodApi
from frontend.format import KST
from frontend.tests.conftest import attach

REVIEW_PAGE = "from frontend.views import reviews\nreviews.render()"


def run_page(api: CineMoodApi) -> AppTest:
    app = AppTest.from_string(REVIEW_PAGE)
    attach(app, api)
    return app.run()


def add_movie(api: CineMoodApi, title: str = "기생충") -> int:
    return api.create_movie({"title": title, "release_date": "2019-05-30", "genres": []})["id"]


def test_page_asks_to_add_a_movie_first(api: CineMoodApi) -> None:
    app = run_page(api)

    assert not app.exception
    assert any("먼저 '영화 추가'" in info.value for info in app.info)


def test_submit_review_shows_sentiment_and_appears_in_latest(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    add_movie(admin_api)
    app = run_page(api)

    app.text_area(key="review_content").input("정말 좋았어요 다시 보고 싶어요")
    app.button[0].click()
    app.run()

    assert not app.exception
    assert any("감성분석이 끝났어요" in success.value for success in app.success)
    assert [metric.value for metric in app.metric] == ["긍정", "9.0", "90.0%"]
    captions = [caption.value for caption in app.caption]
    assert any("영화 ID 1 · 기생충" in text for text in captions)
    assert any("긍정 · 9.0점" in text and "테스터" in text for text in captions)


def test_short_review_is_rejected_before_calling_backend(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    add_movie(admin_api)
    app = run_page(api)

    app.text_area(key="review_content").input("좋아")
    app.button[0].click()
    app.run()

    assert any("5자 이상" in error.value for error in app.error)
    assert api.list_reviews() == []


def test_review_form_needs_login(anonymous_api: CineMoodApi, admin_api: CineMoodApi) -> None:
    add_movie(admin_api)

    app = run_page(anonymous_api)

    assert not app.exception
    assert not app.text_area  # 로그인하지 않으면 입력 폼이 없다
    assert any("로그인한 사람만" in caption.value for caption in app.caption)


def test_latest_list_shows_only_ten_newest_reviews(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie_id = add_movie(admin_api)
    for number in range(12):
        api.create_review(movie_id, f"{number}번째 리뷰입니다 좋았어요")

    app = run_page(api)

    assert any("최근 리뷰 10개" in sub.value for sub in app.subheader)
    contents = [text.value for text in app.markdown if "번째 리뷰입니다" in text.value]
    assert contents == [f"{number}번째 리뷰입니다 좋았어요" for number in range(11, 1, -1)]


def add_reviews(api: CineMoodApi, movie_id: int, count: int, prefix: str = "리뷰") -> None:
    for number in range(count):
        api.create_review(movie_id, f"{prefix} {number}번 정말 좋았어요")


def review_texts(app: AppTest, prefix: str) -> list[str]:
    return [text.value for text in app.markdown if prefix in text.value]


def test_admin_sees_report_button_and_report_hides_review(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie_id = add_movie(admin_api)
    api.create_review(movie_id, "정말 좋았어요 최고의 영화")
    app = run_page(admin_api)

    review_id = admin_api.list_reviews()[0]["id"]
    app.button(key=f"review_report_{review_id}").click()
    app.run()

    assert not app.exception
    assert any("신고로 삭제된 리뷰입니다." in text.value for text in app.markdown)
    assert not any("최고의 영화" in text.value for text in app.markdown)
    assert admin_api.list_reviews()[0]["removed"] is True
    assert not any(button.key == f"review_report_{review_id}" for button in app.button)


def test_regular_user_has_no_report_button(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie_id = add_movie(admin_api)
    api.create_review(movie_id, "정말 좋았어요 최고의 영화")

    app = run_page(api)

    assert not any(str(button.key).startswith("review_report_") for button in app.button)


def test_default_list_has_no_filter_applied(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    add_reviews(api, add_movie(admin_api), 3)

    app = run_page(api)

    assert [sub.value for sub in app.subheader] == ["리뷰 작성", "최근 리뷰 10개"]
    assert not any(button.key == "review_more" for button in app.button)


def test_filter_by_movie_shows_only_that_movies_reviews(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    first = add_movie(admin_api, "기생충")
    second = add_movie(admin_api, "인터스텔라")
    add_reviews(api, first, 2, "기생충평")
    add_reviews(api, second, 3, "인터평")
    app = run_page(api)

    app.selectbox(key="review_filter_movie").select_index(2)
    app.run()

    assert [sub.value for sub in app.subheader][-1] == "리뷰 2개"
    assert len(review_texts(app, "기생충평")) == 2
    assert review_texts(app, "인터평") == []


def test_filter_by_date_uses_today_and_hides_other_days(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    add_reviews(api, add_movie(admin_api), 2)
    app = run_page(api)
    today = datetime.now(KST).date()

    app.date_input(key="review_filter_day").set_value(today)
    app.run()
    assert [sub.value for sub in app.subheader][-1] == "리뷰 2개"

    app.date_input(key="review_filter_day").set_value(today - timedelta(days=1))
    app.run()
    assert any("조건에 맞는 리뷰가 없어요" in info.value for info in app.info)


def test_more_button_loads_ten_more(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie_id = add_movie(admin_api)
    add_reviews(api, movie_id, 12)
    app = run_page(api)
    assert len(review_texts(app, "번 정말 좋았어요")) == 10

    app.button(key="review_more").click()
    app.run()

    assert len(review_texts(app, "번 정말 좋았어요")) == 12
    assert not any(button.key == "review_more" for button in app.button)


def test_search_box_finds_reviews_by_title_or_initials(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    add_reviews(api, add_movie(admin_api, "기생충"), 2, "기생충평")
    add_reviews(api, add_movie(admin_api, "인터스텔라"), 3, "인터평")
    app = run_page(api)

    app.text_input(key="review_filter_query").input("ㄱㅅㅊ")
    app.run()
    assert [sub.value for sub in app.subheader][-1] == "리뷰 2개"
    assert len(review_texts(app, "기생충평")) == 2

    app.text_input(key="review_filter_query").input("인터")
    app.run()
    assert [sub.value for sub in app.subheader][-1] == "리뷰 3개"

    app.text_input(key="review_filter_query").input("없는영화")
    app.run()
    assert any("조건에 맞는 리뷰가 없어요" in info.value for info in app.info)


def test_movie_choices_include_every_registered_movie(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    for number in range(105):
        admin_api.create_movie({"title": f"영화 {number}", "release_date": "2020-01-01"})

    app = run_page(api)

    assert len(app.selectbox(key="review_filter_movie").options) == 106  # 전체 영화 + 105편
