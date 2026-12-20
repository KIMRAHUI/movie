"""영화 담기(보고싶어요) API 테스트."""

from fastapi.testclient import TestClient

from backend.tests.helpers import auth_headers

MOVIES = "/api/v1/movies"
WATCHLIST = "/api/v1/watchlist"


def add_movie(client: TestClient, admin_headers: dict[str, str], title: str) -> int:
    response = client.post(
        MOVIES,
        json={"title": title, "release_date": "2020-01-01", "genres": ["드라마"]},
        headers=admin_headers,
    )
    assert response.status_code == 201
    return int(response.json()["id"])


def test_영화_담기는_멱등하고_최근_담은_순으로_돌려준다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    first = add_movie(client, admin_headers, "기생충")
    second = add_movie(client, admin_headers, "인터스텔라")

    assert client.put(f"{WATCHLIST}/{first}").status_code == 200
    assert client.put(f"{WATCHLIST}/{first}").status_code == 200  # 두 번 담아도 멱등
    assert client.put(f"{WATCHLIST}/{second}").status_code == 200

    response = client.get(WATCHLIST)

    assert response.status_code == 200
    assert [movie["title"] for movie in response.json()] == ["인터스텔라", "기생충"]


def test_담기_취소는_안_담은_영화여도_204로_멱등하다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    movie_id = add_movie(client, admin_headers, "기생충")
    client.put(f"{WATCHLIST}/{movie_id}")

    assert client.delete(f"{WATCHLIST}/{movie_id}").status_code == 204
    assert client.delete(f"{WATCHLIST}/{movie_id}").status_code == 204  # 이미 뺐어도 204
    assert client.delete(f"{WATCHLIST}/9999").status_code == 204
    assert client.get(WATCHLIST).json() == []


def test_없는_영화를_담으면_404(client: TestClient) -> None:
    assert client.put(f"{WATCHLIST}/9999").status_code == 404


def test_로그인하지_않으면_담기_API는_모두_401(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    movie_id = add_movie(client, admin_headers, "기생충")
    client.headers.pop("Authorization")

    assert client.get(WATCHLIST).status_code == 401
    assert client.put(f"{WATCHLIST}/{movie_id}").status_code == 401
    assert client.delete(f"{WATCHLIST}/{movie_id}").status_code == 401


def test_영화를_삭제하면_담기_목록에서도_함께_사라진다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    movie_id = add_movie(client, admin_headers, "기생충")
    assert client.put(f"{WATCHLIST}/{movie_id}").status_code == 200

    assert client.delete(f"{MOVIES}/{movie_id}", headers=admin_headers).status_code == 204
    assert client.get(WATCHLIST).json() == []


def test_담기_목록은_사용자별로_격리된다(client: TestClient, admin_headers: dict[str, str]) -> None:
    first = add_movie(client, admin_headers, "기생충")
    second = add_movie(client, admin_headers, "인터스텔라")
    other = auth_headers(client, "남계정")

    assert client.put(f"{WATCHLIST}/{first}").status_code == 200
    assert client.put(f"{WATCHLIST}/{second}", headers=other).status_code == 200

    assert [movie["title"] for movie in client.get(WATCHLIST).json()] == ["기생충"]
    assert [movie["title"] for movie in client.get(WATCHLIST, headers=other).json()] == [
        "인터스텔라"
    ]

    # 남이 내 영화를 빼도 내 목록은 그대로다
    assert client.delete(f"{WATCHLIST}/{first}", headers=other).status_code == 204
    assert [movie["title"] for movie in client.get(WATCHLIST).json()] == ["기생충"]
