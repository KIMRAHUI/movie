from typing import Any

from fastapi.testclient import TestClient

MOVIES = "/api/v1/movies"


def movie_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "title": "기생충",
        "release_date": "2019-05-30",
        "director": "봉준호",
        "genres": ["드라마", "스릴러"],
        "poster_url": "https://image.tmdb.org/t/p/w500/parasite.jpg",
    }
    payload.update(overrides)
    return payload


def test_create_movie(admin_client: TestClient) -> None:
    response = admin_client.post(MOVIES, json=movie_payload())

    assert response.status_code == 201
    body = response.json()
    assert body["id"] == 1
    assert body["title"] == "기생충"
    assert body["genres"] == ["드라마", "스릴러"]


def test_genres_are_cleaned_and_reused(admin_client: TestClient) -> None:
    admin_client.post(MOVIES, json=movie_payload(genres=[" 드라마 ", "드라마", ""]))
    response = admin_client.post(
        MOVIES, json=movie_payload(title="마더", release_date="2009-05-28", genres=["드라마"])
    )

    assert response.json()["genres"] == ["드라마"]


def test_duplicate_movie_returns_409(admin_client: TestClient) -> None:
    admin_client.post(MOVIES, json=movie_payload())

    response = admin_client.post(MOVIES, json=movie_payload())

    assert response.status_code == 409


def test_invalid_poster_url_returns_422(admin_client: TestClient) -> None:
    response = admin_client.post(MOVIES, json=movie_payload(poster_url="ftp://wrong"))

    assert response.status_code == 422


def test_list_movies_with_filters(admin_client: TestClient) -> None:
    admin_client.post(MOVIES, json=movie_payload())
    admin_client.post(
        MOVIES,
        json=movie_payload(title="인터스텔라", release_date="2014-11-06", genres=["SF"]),
    )

    all_movies = admin_client.get(MOVIES).json()
    by_title = admin_client.get(MOVIES, params={"q": "인터"}).json()
    by_genre = admin_client.get(MOVIES, params={"genre": "드라마"}).json()

    assert [m["title"] for m in all_movies] == ["인터스텔라", "기생충"]  # 최근 등록순
    assert [m["title"] for m in by_title] == ["인터스텔라"]
    assert [m["title"] for m in by_genre] == ["기생충"]


def test_get_movie_and_404(admin_client: TestClient) -> None:
    created = admin_client.post(MOVIES, json=movie_payload()).json()

    assert admin_client.get(f"{MOVIES}/{created['id']}").status_code == 200
    assert admin_client.get(f"{MOVIES}/999").status_code == 404


def test_delete_movie(admin_client: TestClient) -> None:
    created = admin_client.post(MOVIES, json=movie_payload()).json()

    response = admin_client.delete(f"{MOVIES}/{created['id']}")

    assert response.status_code == 204
    assert admin_client.get(f"{MOVIES}/{created['id']}").status_code == 404
    assert admin_client.delete(f"{MOVIES}/{created['id']}").status_code == 404


def test_list_movies_sorted_by_popularity(admin_client: TestClient) -> None:
    quiet = admin_client.post(MOVIES, json=movie_payload(title="조용한 영화")).json()["id"]
    busy = admin_client.post(
        MOVIES, json=movie_payload(title="인기 영화", release_date="2020-01-01")
    )
    busy_id = busy.json()["id"]
    for number in range(3):
        admin_client.post(
            "/api/v1/reviews",
            json={"movie_id": busy_id, "author_name": "민수", "content": f"{number}번째 좋았어요"},
        )
    admin_client.post(
        "/api/v1/reviews",
        json={"movie_id": quiet, "author_name": "민수", "content": "딱 한 번 본 영화예요"},
    )

    titles = [
        movie["title"] for movie in admin_client.get(MOVIES, params={"sort": "popular"}).json()
    ]

    assert titles == ["인기 영화", "조용한 영화"]


def test_popular_sort_puts_unreviewed_movies_last_and_respects_limit(
    admin_client: TestClient,
) -> None:
    admin_client.post(MOVIES, json=movie_payload(title="리뷰 없음"))
    reviewed = admin_client.post(
        MOVIES, json=movie_payload(title="리뷰 있음", release_date="2020-01-01")
    )
    admin_client.post(
        "/api/v1/reviews",
        json={"movie_id": reviewed.json()["id"], "author_name": "민수", "content": "정말 좋았어요"},
    )

    body = admin_client.get(MOVIES, params={"sort": "popular", "limit": 1}).json()

    assert [movie["title"] for movie in body] == ["리뷰 있음"]


def test_영화_등록과_삭제는_관리자만_할_수_있다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    # 일반 사용자는 403
    assert client.post(MOVIES, json=movie_payload()).status_code == 403

    # 관리자는 등록 가능
    created = client.post(MOVIES, json=movie_payload(), headers=admin_headers)
    assert created.status_code == 201
    movie_id = created.json()["id"]

    # 일반 사용자는 삭제 403
    assert client.delete(f"{MOVIES}/{movie_id}").status_code == 403

    # 비로그인은 등록·삭제 401
    client.headers.pop("Authorization")
    assert client.post(MOVIES, json=movie_payload(title="인터스텔라")).status_code == 401
    assert client.delete(f"{MOVIES}/{movie_id}").status_code == 401

    # 관리자는 삭제 가능
    assert client.delete(f"{MOVIES}/{movie_id}", headers=admin_headers).status_code == 204


def test_list_movies_supports_chosung_search(admin_client: TestClient) -> None:
    admin_client.post(MOVIES, json=movie_payload(title="콘스탄틴", release_date="2005-02-08"))
    admin_client.post(MOVIES, json=movie_payload(title="킹콩", release_date="2005-12-14"))
    admin_client.post(MOVIES, json=movie_payload(title="기생충", release_date="2019-05-30"))
    admin_client.post(MOVIES, json=movie_payload(title="코코", release_date="2018-01-11"))
    admin_client.post(MOVIES, json=movie_payload(title="카터", release_date="2022-08-05"))

    by_k = [m["title"] for m in admin_client.get(MOVIES, params={"q": "ㅋ"}).json()]
    by_kt = [m["title"] for m in admin_client.get(MOVIES, params={"q": "ㅋㅌ"}).json()]
    by_partial = [m["title"] for m in admin_client.get(MOVIES, params={"q": "콘스탄"}).json()]
    no_match = admin_client.get(MOVIES, params={"q": "ㅎㅎㅎ"}).json()

    assert set(by_k) == {"콘스탄틴", "킹콩", "코코", "카터"}
    assert "기생충" not in by_k
    assert by_kt == ["카터"]
    assert by_partial == ["콘스탄틴"]
    assert no_match == []
