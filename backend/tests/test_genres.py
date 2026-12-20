from fastapi.testclient import TestClient

from backend.tests.test_movies import MOVIES, movie_payload


def test_genres_are_sorted_by_movie_count(admin_client: TestClient) -> None:
    admin_client.post(MOVIES, json=movie_payload(title="A", genres=["드라마", "스릴러"]))
    admin_client.post(MOVIES, json=movie_payload(title="B", genres=["드라마"]))
    admin_client.post(MOVIES, json=movie_payload(title="C", genres=["SF"]))

    body = admin_client.get("/api/v1/genres").json()

    assert body == [
        {"name": "드라마", "movie_count": 2},
        {"name": "SF", "movie_count": 1},
        {"name": "스릴러", "movie_count": 1},
    ]


def test_genres_without_movies_are_hidden(admin_client: TestClient) -> None:
    movie_id = admin_client.post(MOVIES, json=movie_payload(genres=["드라마"])).json()["id"]
    admin_client.delete(f"{MOVIES}/{movie_id}")

    assert admin_client.get("/api/v1/genres").json() == []
