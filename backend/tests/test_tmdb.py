import httpx
from fastapi.testclient import TestClient

from backend.app.services.tmdb import TmdbClient, TmdbNotFoundError


def test_검색_결과를_돌려준다(client: TestClient) -> None:
    response = client.get("/api/v1/tmdb/search", params={"q": "기생충"})
    assert response.status_code == 200
    assert response.json()[0]["tmdb_id"] == 496243


def test_가져오기하면_영화가_등록된다(client: TestClient) -> None:
    response = client.post("/api/v1/tmdb/import/496243")
    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "기생충"
    assert body["director"] == "봉준호"
    assert client.get(f"/api/v1/movies/{body['id']}").status_code == 200


def test_같은_영화를_두번_가져오면_409(client: TestClient) -> None:
    client.post("/api/v1/tmdb/import/496243")
    assert client.post("/api/v1/tmdb/import/496243").status_code == 409


def test_TMDB에_없는_id는_404(client: TestClient) -> None:
    assert client.post("/api/v1/tmdb/import/1").status_code == 404


def _client_with(handler: httpx.MockTransport) -> TmdbClient:
    http = httpx.Client(base_url="https://api.themoviedb.org/3", transport=handler)
    return TmdbClient("test-token", client=http)


def test_상세_응답에서_감독과_장르를_뽑는다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": 1,
                "title": "테스트 영화",
                "release_date": "2020-01-02",
                "poster_path": "/a.jpg",
                "overview": "",
                "genres": [{"id": 1, "name": "드라마"}],
                "credits": {
                    "crew": [
                        {"job": "Writer", "name": "작가"},
                        {"job": "Director", "name": "감독"},
                    ]
                },
            },
        )

    movie = _client_with(httpx.MockTransport(handler)).get_movie(1)
    assert movie.director == "감독"
    assert movie.genres == ["드라마"]
    assert movie.poster_url == "https://image.tmdb.org/t/p/w500/a.jpg"
    assert movie.overview is None


def test_404_응답은_NotFound_예외() -> None:
    client = _client_with(httpx.MockTransport(lambda r: httpx.Response(404)))
    try:
        client.get_movie(999)
    except TmdbNotFoundError:
        return
    raise AssertionError("예외가 발생해야 한다")
