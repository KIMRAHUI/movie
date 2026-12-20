"""내 영화 페이지 AppTest: 담은 영화 목록, 바로 담기 취소, 상세 이동."""

from streamlit.testing.v1 import AppTest

from frontend.api import CineMoodApi
from frontend.tests.conftest import ApiFactory, attach

MY_PAGE = "from frontend.views import my_page\nmy_page.render()"


def run_my_page(api: CineMoodApi) -> AppTest:
    app = AppTest.from_string(MY_PAGE)
    attach(app, api)
    return app.run()


def test_anonymous_visitor_sees_login_notice(anonymous_api: CineMoodApi) -> None:
    app = run_my_page(anonymous_api)

    assert not app.exception
    assert any("로그인한 사람만" in caption.value for caption in app.caption)


def test_empty_watchlist_shows_guide_message(api: CineMoodApi) -> None:
    app = run_my_page(api)

    assert not app.exception
    assert any("아직 담은 영화가 없어요" in info.value for info in app.info)


def test_watchlist_cards_show_saved_movies_and_can_remove_directly(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    first = admin_api.create_movie({"title": "기생충", "genres": ["드라마"]})
    second = admin_api.create_movie({"title": "인터스텔라", "genres": ["SF"]})
    api.add_watchlist(first["id"])
    api.add_watchlist(second["id"])

    app = run_my_page(api)

    assert not app.exception
    titles = [md.value for md in app.markdown if md.value.startswith("**")]
    assert titles == ["**인터스텔라**", "**기생충**"]

    app.button(key=f"my_unwatch_{second['id']}").click()
    app.run()

    assert not app.exception
    assert [movie["title"] for movie in api.list_watchlist()] == ["기생충"]
    titles_after = [md.value for md in app.markdown if md.value.startswith("**")]
    assert titles_after == ["**기생충**"]


def test_watchlist_card_opens_movie_detail(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie = admin_api.create_movie({"title": "기생충", "genres": ["드라마"]})
    api.add_watchlist(movie["id"])
    app = run_my_page(api)

    app.button(key=f"my_detail_{movie['id']}").click()
    app.run()

    assert not app.exception
    assert app.query_params["movie"] == str(movie["id"])
    assert [h.value for h in app.subheader][0] == "기생충"


def test_my_page_has_watchlist_and_my_reviews_tabs(api: CineMoodApi) -> None:
    app = run_my_page(api)

    assert not app.exception
    assert [tab.label for tab in app.tabs] == ["담은 영화", "내가 쓴 리뷰"]
    assert any("아직 작성한 리뷰가 없어요" in info.value for info in app.info)


def test_my_reviews_tab_shows_only_mine_and_opens_detail_on_title_click(
    admin_api: CineMoodApi, api: CineMoodApi, make_api: ApiFactory
) -> None:
    movie = admin_api.create_movie({"title": "기생충", "genres": ["드라마"]})
    mine = api.create_review(movie["id"], "내가 쓴 정말 좋은 리뷰예요")
    make_api("남계정").create_review(movie["id"], "남이 쓴 리뷰는 안 보여야 해요")

    app = run_my_page(api)

    assert not app.exception
    texts = [md.value for md in app.markdown]
    assert "내가 쓴 정말 좋은 리뷰예요" in texts
    assert "남이 쓴 리뷰는 안 보여야 해요" not in texts

    app.button(key=f"my_review_movie_{mine['id']}").click()
    app.run()

    assert not app.exception
    assert app.query_params["movie"] == str(movie["id"])
    assert [h.value for h in app.subheader][0] == "기생충"


def test_my_reviews_tab_reuses_edit_and_delete_ui(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie = admin_api.create_movie({"title": "기생충"})
    review = api.create_review(movie["id"], "처음에 쓴 리뷰 내용이에요")
    app = run_my_page(api)

    app.text_area(key=f"review_edit_{review['id']}_c").input("수정된 리뷰 내용 정말 좋아요")
    next(b for b in app.button if b.label == "저장" and b.key and "review_edit" in b.key).click()
    app.run()

    assert not app.exception
    updated, _ = api.list_my_reviews_page()
    assert updated[0]["content"] == "수정된 리뷰 내용 정말 좋아요"

    next(b for b in app.button if b.key == f"review_del_{review['id']}").click()
    app.run()

    assert not app.exception
    assert api.list_my_reviews_page() == ([], 0)


def test_my_reviews_tab_shows_removed_notice_without_edit_form(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie = admin_api.create_movie({"title": "기생충"})
    review = api.create_review(movie["id"], "신고 처리될 리뷰 내용이에요")
    admin_api.remove_review(review["id"])

    app = run_my_page(api)

    assert not app.exception
    assert any("신고로 삭제된 리뷰입니다." in md.value for md in app.markdown)
    assert "신고 처리될 리뷰 내용이에요" not in [md.value for md in app.markdown]
    assert not [t for t in app.text_area if str(t.key).startswith("review_edit_")]
    assert any(b.key == f"review_del_{review['id']}" for b in app.button)


def test_my_reviews_tab_paginates_ten_per_page(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    movie = admin_api.create_movie({"title": "기생충"})
    for number in range(12):
        api.create_review(movie["id"], f"{number}번째 내 리뷰 내용입니다")

    app = run_my_page(api)

    assert not app.exception
    shown = [md.value for md in app.markdown if md.value.endswith("번째 내 리뷰 내용입니다")]
    assert shown == [f"{n}번째 내 리뷰 내용입니다" for n in range(11, 1, -1)]

    app.button(key="my_rp_2").click()
    app.run()

    shown_page2 = [md.value for md in app.markdown if md.value.endswith("번째 내 리뷰 내용입니다")]
    assert shown_page2 == ["1번째 내 리뷰 내용입니다", "0번째 내 리뷰 내용입니다"]
