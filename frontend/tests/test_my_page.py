"""내 영화 페이지 AppTest: 담은 영화 목록, 바로 담기 취소, 상세 이동."""

from streamlit.testing.v1 import AppTest

from frontend.api import CineMoodApi
from frontend.tests.conftest import attach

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
