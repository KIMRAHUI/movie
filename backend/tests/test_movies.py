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


def test_create_movie(client: TestClient) -> None:
    response = client.post(MOVIES, json=movie_payload())

    assert response.status_code == 201
    body = response.json()
    assert body["id"] == 1
    assert body["title"] == "기생충"
    assert body["genres"] == ["드라마", "스릴러"]


def test_genres_are_cleaned_and_reused(client: TestClient) -> None:
    client.post(MOVIES, json=movie_payload(genres=[" 드라마 ", "드라마", ""]))
    response = client.post(
        MOVIES, json=movie_payload(title="마더", release_date="2009-05-28", genres=["드라마"])
    )

    assert response.json()["genres"] == ["드라마"]


def test_duplicate_movie_returns_409(client: TestClient) -> None:
    client.post(MOVIES, json=movie_payload())

    response = client.post(MOVIES, json=movie_payload())

    assert response.status_code == 409


def test_invalid_poster_url_returns_422(client: TestClient) -> None:
    response = client.post(MOVIES, json=movie_payload(poster_url="ftp://wrong"))

    assert response.status_code == 422


def test_list_movies_with_filters(client: TestClient) -> None:
    client.post(MOVIES, json=movie_payload())
    client.post(
        MOVIES,
        json=movie_payload(title="인터스텔라", release_date="2014-11-06", genres=["SF"]),
    )

    all_movies = client.get(MOVIES).json()
    by_title = client.get(MOVIES, params={"q": "인터"}).json()
    by_genre = client.get(MOVIES, params={"genre": "드라마"}).json()

    assert [m["title"] for m in all_movies] == ["인터스텔라", "기생충"]  # 최근 등록순
    assert [m["title"] for m in by_title] == ["인터스텔라"]
    assert [m["title"] for m in by_genre] == ["기생충"]


def test_get_movie_and_404(client: TestClient) -> None:
    created = client.post(MOVIES, json=movie_payload()).json()

    assert client.get(f"{MOVIES}/{created['id']}").status_code == 200
    assert client.get(f"{MOVIES}/999").status_code == 404


def test_delete_movie(client: TestClient) -> None:
    created = client.post(MOVIES, json=movie_payload()).json()

    response = client.delete(f"{MOVIES}/{created['id']}")

    assert response.status_code == 204
    assert client.get(f"{MOVIES}/{created['id']}").status_code == 404
    assert client.delete(f"{MOVIES}/{created['id']}").status_code == 404


def test_list_movies_sorted_by_popularity(client: TestClient) -> None:
    quiet = client.post(MOVIES, json=movie_payload(title="조용한 영화")).json()["id"]
    busy = client.post(MOVIES, json=movie_payload(title="인기 영화", release_date="2020-01-01"))
    busy_id = busy.json()["id"]
    for number in range(3):
        client.post(
            "/api/v1/reviews",
            json={"movie_id": busy_id, "author_name": "민수", "content": f"{number}번째 좋았어요"},
        )
    client.post(
        "/api/v1/reviews",
        json={"movie_id": quiet, "author_name": "민수", "content": "딱 한 번 본 영화예요"},
    )

    titles = [movie["title"] for movie in client.get(MOVIES, params={"sort": "popular"}).json()]

    assert titles == ["인기 영화", "조용한 영화"]


def test_popular_sort_puts_unreviewed_movies_last_and_respects_limit(client: TestClient) -> None:
    client.post(MOVIES, json=movie_payload(title="리뷰 없음"))
    reviewed = client.post(MOVIES, json=movie_payload(title="리뷰 있음", release_date="2020-01-01"))
    client.post(
        "/api/v1/reviews",
        json={"movie_id": reviewed.json()["id"], "author_name": "민수", "content": "정말 좋았어요"},
    )

    body = client.get(MOVIES, params={"sort": "popular", "limit": 1}).json()

    assert [movie["title"] for movie in body] == ["리뷰 있음"]
