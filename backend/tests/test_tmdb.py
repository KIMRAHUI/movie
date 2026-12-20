import httpx
from fastapi.testclient import TestClient

from backend.app.db import build_engine
from backend.app.main import create_app
from backend.app.services.tmdb import TmdbClient, TmdbError, TmdbNotFoundError, TmdbSearchItem
from backend.tests.conftest import ADMIN_NICKNAME, FakeCatalog
from backend.tests.helpers import auth_headers


def test_검색_결과를_돌려준다(client: TestClient) -> None:
    response = client.get("/api/v1/tmdb/search", params={"q": "기생충"})
    assert response.status_code == 200
    assert response.json()[0]["tmdb_id"] == 496243


def test_검색_결과에_등록_여부가_표시된다(admin_client: TestClient) -> None:
    before = admin_client.get("/api/v1/tmdb/search", params={"q": "기생충"}).json()
    assert before[0]["registered"] is False

    admin_client.post("/api/v1/tmdb/import/496243")

    after = admin_client.get("/api/v1/tmdb/search", params={"q": "기생충"}).json()
    assert after[0]["registered"] is True
    assert after[0]["movie_id"] is not None
    assert before[0]["movie_id"] is None


def test_직접_등록한_영화도_제목과_개봉일이_같으면_등록됨으로_본다(
    admin_client: TestClient,
) -> None:
    admin_client.post("/api/v1/movies", json={"title": "기생충", "release_date": "2019-05-30"})

    result = admin_client.get("/api/v1/tmdb/search", params={"q": "기생충"}).json()

    assert result[0]["registered"] is True


def test_장르별_둘러보기는_한_페이지씩_돌려준다(client: TestClient) -> None:
    first = client.get("/api/v1/tmdb/discover", params={"genre": "액션"})
    second = client.get("/api/v1/tmdb/discover", params={"genre": "액션", "page": 2})

    assert first.status_code == 200
    assert len(first.json()) == FakeCatalog.PAGE_SIZE
    assert {item["tmdb_id"] for item in first.json()}.isdisjoint(
        item["tmdb_id"] for item in second.json()
    )
    assert all(item["registered"] is False for item in first.json())


def test_둘러보기에서_가져온_영화는_등록됨으로_표시된다(admin_client: TestClient) -> None:
    items = admin_client.get("/api/v1/tmdb/discover", params={"genre": "액션"}).json()
    assert admin_client.post(f"/api/v1/tmdb/import/{items[0]['tmdb_id']}").status_code == 201

    again = admin_client.get("/api/v1/tmdb/discover", params={"genre": "액션"}).json()

    assert [item["registered"] for item in again] == [True, False, False, False, False]


def test_둘러보기는_장르_없이_종류로도_볼_수_있다(client: TestClient) -> None:
    response = client.get("/api/v1/tmdb/discover", params={"category": "top_rated"})

    assert response.status_code == 200
    assert len(response.json()) == FakeCatalog.PAGE_SIZE


def test_둘러보기는_잘못된_입력을_거절한다(client: TestClient) -> None:
    assert client.get("/api/v1/tmdb/discover", params={"genre": "없는장르"}).status_code == 422
    assert client.get("/api/v1/tmdb/discover", params={"page": 0}).status_code == 422
    assert client.get("/api/v1/tmdb/discover", params={"page": 21}).status_code == 422
    assert client.get("/api/v1/tmdb/discover", params={"category": "x"}).status_code == 422


def test_가져오기하면_영화가_등록된다(admin_client: TestClient) -> None:
    response = admin_client.post("/api/v1/tmdb/import/496243")
    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "기생충"
    assert body["director"] == "봉준호"
    assert admin_client.get(f"/api/v1/movies/{body['id']}").status_code == 200


def test_같은_영화를_두번_가져오면_409(admin_client: TestClient) -> None:
    admin_client.post("/api/v1/tmdb/import/496243")
    assert admin_client.post("/api/v1/tmdb/import/496243").status_code == 409


def test_TMDB에_없는_id는_404(admin_client: TestClient) -> None:
    assert admin_client.post("/api/v1/tmdb/import/1").status_code == 404


def test_TMDB_가져오기는_일반_사용자는_403(client: TestClient) -> None:
    assert client.post("/api/v1/tmdb/import/496243").status_code == 403
    assert client.post(BULK, json={"count": 1}).status_code == 403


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
                    "crew": [{"job": "Writer", "name": "작가"}, {"job": "Director", "name": "감독"}]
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


# ---------------------------------------------------------------- 일괄 가져오기
BULK = "/api/v1/tmdb/import-bulk"


def test_일괄_가져오기는_여러_페이지를_넘겨_요청한_편수를_채운다(admin_client: TestClient) -> None:
    response = admin_client.post(BULK, json={"category": "popular", "count": 7})

    assert response.status_code == 201
    body = response.json()
    assert len(body["imported"]) == 7  # 한 페이지가 5편이라 두 번째 페이지까지 넘긴다
    assert body["skipped"] == 0
    assert len(admin_client.get("/api/v1/movies").json()) == 7


def test_일괄_가져오기를_다시_하면_이미_있는_영화는_건너뛴다(admin_client: TestClient) -> None:
    first = admin_client.post(BULK, json={"category": "popular", "count": 5}).json()

    second = admin_client.post(BULK, json={"category": "popular", "count": 5}).json()

    assert first["skipped"] == 0
    assert second["skipped"] == 5  # 첫 페이지 5편은 이미 등록됨
    first_ids = {movie["tmdb_id"] for movie in first["imported"]}
    assert all(movie["tmdb_id"] not in first_ids for movie in second["imported"])
    assert len(admin_client.get("/api/v1/movies", params={"limit": 100}).json()) == 10


def test_장르를_고르면_장르마다_가져온다(admin_client: TestClient) -> None:
    response = admin_client.post(BULK, json={"genres": ["액션", "로맨스"], "count": 3})

    assert response.status_code == 201
    fake = FakeCatalog()
    expected = {item.tmdb_id for item in fake.discover("popular", "액션")[:3]}
    expected |= {item.tmdb_id for item in fake.discover("popular", "로맨스")[:3]}
    assert {movie["tmdb_id"] for movie in response.json()["imported"]} == expected


def test_알_수_없는_장르는_422(admin_client: TestClient) -> None:
    response = admin_client.post(BULK, json={"genres": ["없는장르"], "count": 3})

    assert response.status_code == 422
    assert "없는장르" in response.json()["detail"]


def test_한_번에_너무_많이_가져오려_하면_422(admin_client: TestClient) -> None:
    response = admin_client.post(
        BULK, json={"genres": ["액션", "로맨스", "SF", "공포", "드라마"], "count": 10}
    )

    assert response.status_code == 422


def test_TMDB_목록을_못_받으면_502() -> None:
    class BrokenCatalog(FakeCatalog):
        def discover(
            self, category: str, genre: str | None = None, page: int = 1
        ) -> list[TmdbSearchItem]:
            raise TmdbError("TMDB 서버에 연결할 수 없습니다")

    app = create_app(engine=build_engine("sqlite://"), catalog=BrokenCatalog())
    with TestClient(app) as broken:
        broken.headers.update(auth_headers(broken, ADMIN_NICKNAME))
        response = broken.post(BULK, json={"count": 3})

    assert response.status_code == 502


def test_discover는_카테고리별_경로와_장르_필터를_쓴다() -> None:
    seen: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return httpx.Response(
            200, json={"results": [{"id": 1, "title": "영화", "poster_path": "/a.jpg"}]}
        )

    client = _client_with(httpx.MockTransport(handler))

    items = client.discover("popular", page=2)
    client.discover("now_playing")
    client.discover("popular", genre="액션")

    assert items[0].poster_url == "https://image.tmdb.org/t/p/w500/a.jpg"
    assert seen[0].path.endswith("/movie/popular") and seen[0].params["page"] == "2"
    assert seen[1].path.endswith("/movie/now_playing") and seen[1].params["region"] == "KR"
    assert seen[2].path.endswith("/discover/movie")
    assert seen[2].params["with_genres"] == "28"


# ---------------------------------------------------------------- 예고편
def test_TMDB로_가져온_영화는_예고편_주소가_있다(admin_client: TestClient) -> None:
    movie = admin_client.post("/api/v1/tmdb/import/496243").json()

    response = admin_client.get(f"/api/v1/movies/{movie['id']}/trailer")

    assert response.status_code == 200
    assert response.json() == {"url": "https://www.youtube.com/watch?v=abc123"}


def test_직접_등록한_영화는_예고편이_null(admin_client: TestClient) -> None:
    movie = admin_client.post("/api/v1/movies", json={"title": "직접 등록"}).json()

    assert admin_client.get(f"/api/v1/movies/{movie['id']}/trailer").json() == {"url": None}


def test_없는_영화의_예고편은_404(client: TestClient) -> None:
    assert client.get("/api/v1/movies/999/trailer").status_code == 404


def test_예고편은_공식_유튜브_트레일러를_고르고_한국어가_없으면_영어로_찾는다() -> None:
    languages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        languages.append(request.url.params["language"])
        results = (
            []
            if request.url.params["language"] == "ko-KR"
            else [
                {"site": "Vimeo", "type": "Trailer", "key": "v1"},
                {"site": "YouTube", "type": "Teaser", "key": "t1"},
                {"site": "YouTube", "type": "Trailer", "key": "unofficial", "official": False},
                {"site": "YouTube", "type": "Trailer", "key": "official", "official": True},
            ]
        )
        return httpx.Response(200, json={"results": results})

    url = _client_with(httpx.MockTransport(handler)).get_trailer(1)

    assert languages == ["ko-KR", "en-US"]
    assert url == "https://www.youtube.com/watch?v=official"
