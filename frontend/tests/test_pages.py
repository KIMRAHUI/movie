"""Streamlit AppTest로 페이지를 실제로 실행해 본다. 백엔드는 진짜 FastAPI 앱이다."""

from typing import Any

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from frontend.api import CineMoodApi
from frontend.tests.conftest import attach

LIST_PAGE = "from frontend.views import movie_list\nmovie_list.render()"
ADD_PAGE = "from frontend.views import movie_add\nmovie_add.render()"


def run_page(script: str, api: CineMoodApi) -> AppTest:
    app = AppTest.from_string(script)
    attach(app, api)  # 진짜 백엔드에 연결된 클라이언트를 세션에 넣는다
    return app.run()


def add_reviewed_movie(api: CineMoodApi, title: str, genres: list[str], reviews: int) -> int:
    movie = api.create_movie({"title": title, "release_date": "2019-05-30", "genres": genres})
    for number in range(reviews):
        api.create_review(movie["id"], f"{title} {number}번째 리뷰 정말 좋았어요")
    return movie["id"]


def subheaders(app: AppTest) -> list[str]:
    return [sub.value for sub in app.subheader]


def test_list_page_shows_empty_message(api: CineMoodApi) -> None:
    app = run_page(LIST_PAGE, api)

    assert not app.exception
    assert subheaders(app) == []  # 영화가 없으면 줄도 없다


def test_home_shows_recent_popular_and_genre_rows(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    add_reviewed_movie(admin_api, "기생충", ["드라마", "스릴러"], reviews=2)
    add_reviewed_movie(admin_api, "인터스텔라", ["SF", "드라마"], reviews=0)

    app = run_page(LIST_PAGE, api)

    assert not app.exception
    assert subheaders(app) == ["최근 등록", "인기", "드라마", "SF", "스릴러"]
    texts = [md.value for md in app.markdown]
    assert "**기생충**" in texts
    captions = [caption.value for caption in app.caption]
    assert "리뷰 온도 90° · 2개" in captions
    assert "아직 리뷰가 없어요" in captions  # 인터스텔라


def test_home_hides_popular_row_when_nobody_reviewed(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    add_reviewed_movie(admin_api, "인터스텔라", ["SF"], reviews=0)

    app = run_page(LIST_PAGE, api)

    assert subheaders(app) == ["최근 등록", "SF"]


def test_search_switches_to_grid_with_matches_only(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    add_reviewed_movie(admin_api, "기생충", ["드라마"], reviews=1)
    add_reviewed_movie(admin_api, "인터스텔라", ["SF"], reviews=1)
    app = run_page(LIST_PAGE, api)

    app.text_input(key="list_query").input("인터")
    app.run()

    titles = [md.value for md in app.markdown if md.value.startswith("**")]
    assert titles == ["**인터스텔라**"]
    assert subheaders(app) == []
    assert any("총 1편" in caption.value for caption in app.caption)


def test_search_supports_chosung_on_movie_list(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    add_reviewed_movie(admin_api, "카터", ["액션"], reviews=1)
    add_reviewed_movie(admin_api, "기생충", ["드라마"], reviews=1)
    app = run_page(LIST_PAGE, api)

    app.text_input(key="list_query").input("ㅋㅌ")
    app.run()

    titles = [md.value for md in app.markdown if md.value.startswith("**")]
    assert titles == ["**카터**"]


def test_all_view_sorts_by_popularity(admin_api: CineMoodApi, api: CineMoodApi) -> None:
    add_reviewed_movie(admin_api, "조용한 영화", ["드라마"], reviews=1)
    add_reviewed_movie(admin_api, "인기 영화", ["드라마"], reviews=3)
    app = run_page(LIST_PAGE, api)

    app.radio(key="list_mode").set_value("전체 보기")
    app.run()
    app.selectbox(key="list_sort").select("인기순")
    app.run()

    titles = [md.value for md in app.markdown if md.value.startswith("**")]
    assert titles == ["**인기 영화**", "**조용한 영화**"]


def test_add_page_registers_movie_from_form(admin_api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, admin_api)

    app.text_input(key="form_title").input("인터스텔라")
    app.text_input(key="form_director").input("크리스토퍼 놀란")
    app.multiselect(key="form_genres").select("SF")
    app.button[0].click()
    app.run()

    assert not app.exception
    assert [movie["title"] for movie in admin_api.list_movies()] == ["인터스텔라"]
    assert any("등록했습니다" in success.value for success in app.success)


def test_add_page_requires_title(admin_api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, admin_api)

    app.button[0].click()
    app.run()

    assert any("제목을 입력해 주세요" in error.value for error in app.error)
    assert admin_api.list_movies() == []


def test_add_page_imports_from_tmdb(admin_api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, admin_api)

    app.text_input(key="tmdb_query").input("기생충")
    next(b for b in app.button if b.label == "TMDB에서 검색").click()
    app.run()
    app.button(key="search_import_496243").click()
    app.run()

    assert not app.exception
    assert [movie["title"] for movie in admin_api.list_movies()] == ["기생충"]


def test_imported_movie_is_locked_in_search_results(admin_api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, admin_api)
    app.text_input(key="tmdb_query").input("기생충")
    next(b for b in app.button if b.label == "TMDB에서 검색").click()
    app.run()
    app.button(key="search_import_496243").click()
    app.run()  # 가져오자마자 같은 화면에서 막힌 "등록됨" 버튼으로 바뀐다

    assert not any(button.key == "search_import_496243" for button in app.button)
    assert app.button(key="search_done_496243").disabled


def test_search_marks_manually_added_movie_as_registered(admin_api: CineMoodApi) -> None:
    admin_api.create_movie({"title": "기생충", "release_date": "2019-05-30"})
    app = run_page(ADD_PAGE, admin_api)

    app.text_input(key="tmdb_query").input("기생충")
    next(b for b in app.button if b.label == "TMDB에서 검색").click()
    app.run()

    assert app.button(key="search_done_496243").disabled


def browse_keys(app: AppTest, prefix: str) -> list[str]:
    return [str(button.key) for button in app.button if str(button.key).startswith(prefix)]


def test_browse_tab_lists_genre_movies_and_imports_one(admin_api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, admin_api)

    app.selectbox(key="browse_genre").select("액션")
    app.run()
    import_keys = browse_keys(app, "browse_import_")
    assert len(import_keys) == 5
    app.button(key=import_keys[0]).click()
    app.run()

    assert not app.exception
    assert len(admin_api.list_movies()) == 1
    assert len(browse_keys(app, "browse_import_")) == 4
    assert len(browse_keys(app, "browse_done_")) == 1


def test_registered_movie_can_be_deleted_from_browse_tab(admin_api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, admin_api)
    app.button(key=browse_keys(app, "browse_import_")[0]).click()
    app.run()
    assert len(admin_api.list_movies()) == 1
    done_key = browse_keys(app, "browse_done_")[0]
    delete_key = done_key.replace("browse_done_", "browse_del_")

    app.button(key=delete_key).click()
    app.run()

    assert not app.exception
    assert admin_api.list_movies() == []
    assert browse_keys(app, "browse_done_") == []
    assert len(browse_keys(app, "browse_import_")) == 5


def test_registered_movie_can_be_deleted_from_search_results(admin_api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, admin_api)
    app.text_input(key="tmdb_query").input("기생충")
    next(b for b in app.button if b.label == "TMDB에서 검색").click()
    app.run()
    app.button(key="search_import_496243").click()
    app.run()

    app.button(key="search_del_496243").click()
    app.run()

    assert admin_api.list_movies() == []
    assert app.button(key="search_import_496243")


def test_browse_pages_and_resets_when_genre_changes(admin_api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, admin_api)
    first_page = browse_keys(app, "browse_import_")

    app.button(key="browse_next").click()
    app.run()
    second_page = browse_keys(app, "browse_import_")
    assert second_page and second_page != first_page
    assert app.session_state["browse_page"] == 2

    app.selectbox(key="browse_genre").select("SF")
    app.run()
    assert app.session_state["browse_page"] == 1
    assert app.button(key="browse_prev").disabled


def test_bulk_import_registers_movies_and_reports_counts(admin_api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, admin_api)
    app.slider(key="bulk_count").set_value(3)

    next(button for button in app.button if button.label == "가져오기").click()
    app = app.run()

    assert not app.exception
    assert any("3편을 등록했어요" in success.value for success in app.success)
    assert len(admin_api.list_movies()) == 3


def test_detail_opens_from_card_and_back_button_returns_to_list(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie_id = add_reviewed_movie(admin_api, "기생충", ["드라마"], reviews=1)
    app = run_page(LIST_PAGE, api)

    app.button(key=f"recent_{movie_id}").click()
    app.run()

    assert app.query_params["movie"] == str(movie_id)
    assert [h.value for h in app.subheader][0] == "기생충"

    app.button(key="detail_back").click()
    app.run()

    assert "movie" not in app.query_params
    assert subheaders(app)[0] == "최근 등록"


def test_movie_without_poster_gets_placeholder_image(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    admin_api.create_movie({"title": "포스터 없는 영화"})

    app = run_page(LIST_PAGE, api)

    assert not app.exception
    assert len(app.get("imgs")) >= 1 or len(app.get("image")) >= 1


def test_add_page_asks_visitors_to_log_in_first(anonymous_api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, anonymous_api)

    assert not app.exception
    assert not app.text_input  # 폼이 없다
    assert any("로그인한 사람만" in caption.value for caption in app.caption)


def test_add_page_blocks_non_admin_user(api: CineMoodApi) -> None:
    app = run_page(ADD_PAGE, api)

    assert not app.exception
    assert not app.text_input
    assert any("관리자만" in warning.value for warning in app.warning)


def test_navigation_shows_add_page_only_for_admin(
    monkeypatch: pytest.MonkeyPatch,
    admin_api: CineMoodApi,
    api: CineMoodApi,
    anonymous_api: CineMoodApi,
) -> None:
    seen: list[list[str]] = []
    real_navigation = st.navigation

    def spy_navigation(pages: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append([page.title for page in pages])
        return real_navigation(pages, *args, **kwargs)

    monkeypatch.setattr(st, "navigation", spy_navigation)
    for client_api in (admin_api, api, anonymous_api):
        app = AppTest.from_file("../app.py")
        attach(app, client_api)
        app.run()
        assert not app.exception

    assert seen == [
        ["영화 목록", "영화 추가", "리뷰", "내 영화"],
        ["영화 목록", "리뷰", "내 영화"],
        ["영화 목록", "리뷰", "내 영화"],
    ]


def test_logout_closes_detail_and_returns_to_movie_list(
    admin_api: CineMoodApi, api: CineMoodApi
) -> None:
    movie_id = add_reviewed_movie(admin_api, "기생충", ["드라마"], reviews=1)
    app = AppTest.from_file("../app.py")
    attach(app, api)
    app.query_params["movie"] = str(movie_id)  # 상세 화면을 연 상태
    app.run()
    assert not app.exception
    assert any(button.key == "detail_back" for button in app.button)

    app.button(key="logout").click()
    app.run()

    assert not app.exception
    assert "movie" not in app.query_params
    assert not any(button.key == "detail_back" for button in app.button)
    assert "auth_user" not in app.session_state


def test_backend_status_shows_nothing_when_connected(api: CineMoodApi) -> None:
    app = run_page("from frontend import session\nsession.show_backend_status()", api)

    assert not app.exception
    assert len(app.sidebar.caption) == 0
    assert len(app.sidebar.error) == 0
