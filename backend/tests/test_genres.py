from fastapi.testclient import TestClient

from backend.tests.test_movies import MOVIES, movie_payload


def test_genres_are_sorted_by_movie_count(client: TestClient) -> None:
    client.post(MOVIES, json=movie_payload(title="A", genres=["드라마", "스릴러"]))
    client.post(MOVIES, json=movie_payload(title="B", genres=["드라마"]))
    client.post(MOVIES, json=movie_payload(title="C", genres=["SF"]))

    body = client.get("/api/v1/genres").json()

    assert body == [
        {"name": "드라마", "movie_count": 2},
        {"name": "SF", "movie_count": 1},
        {"name": "스릴러", "movie_count": 1},
    ]


def test_genres_without_movies_are_hidden(client: TestClient) -> None:
    movie_id = client.post(MOVIES, json=movie_payload(genres=["드라마"])).json()["id"]
    client.delete(f"{MOVIES}/{movie_id}")

    assert client.get("/api/v1/genres").json() == []
