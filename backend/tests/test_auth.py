from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from backend.app.config import get_settings
from backend.app.models import User
from backend.app.services.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

SIGNUP = "/api/v1/auth/signup"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"


def signup(client: TestClient, nickname: str = "영화광", password: str = "pass1234") -> Any:
    return client.post(SIGNUP, json={"nickname": nickname, "password": password})


def test_비밀번호는_해시로_저장되고_맞는지_확인할_수_있다() -> None:
    stored = hash_password("pass1234")

    assert "pass1234" not in stored
    assert stored.startswith("scrypt$")
    assert verify_password("pass1234", stored) is True
    assert verify_password("pass12345", stored) is False
    assert verify_password("pass1234", "깨진-값") is False
    assert hash_password("pass1234") != stored  # salt가 달라서 매번 다른 값이 나온다


def test_가입하면_토큰을_받고_바로_내_정보를_볼_수_있다(client: TestClient) -> None:
    response = signup(client)

    assert response.status_code == 201
    body = response.json()
    assert body["user"]["nickname"] == "영화광"
    assert "password" not in str(body)
    me = client.get(ME, headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.json()["nickname"] == "영화광"


def test_비밀번호_원문은_DB에_없다(client: TestClient) -> None:
    signup(client, password="pass1234")

    with Session(client.app.state.engine) as session:  # type: ignore[attr-defined]
        user = session.exec(select(User).where(User.nickname == "영화광")).one()

    assert "pass1234" not in user.password_hash


def test_같은_닉네임으로_또_가입하면_409(client: TestClient) -> None:
    signup(client)

    assert signup(client).status_code == 409


def test_닉네임과_비밀번호_규칙(client: TestClient) -> None:
    assert signup(client, nickname="a").status_code == 422  # 너무 짧음
    assert signup(client, nickname="띄어 쓰기").status_code == 422  # 공백 불가
    assert signup(client, nickname="<script>").status_code == 422  # 특수문자 불가
    assert signup(client, password="short").status_code == 422  # 8자 미만


def test_로그인은_맞는_비밀번호만_통과한다(client: TestClient) -> None:
    signup(client)

    ok = client.post(LOGIN, json={"nickname": "영화광", "password": "pass1234"})
    wrong = client.post(LOGIN, json={"nickname": "영화광", "password": "wrong-pass"})
    unknown = client.post(LOGIN, json={"nickname": "없는사람", "password": "pass1234"})

    assert ok.status_code == 200
    assert wrong.status_code == 401
    assert unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]  # 가입 여부를 알려 주지 않는다


def test_토큰이_없거나_틀리면_401(client: TestClient) -> None:
    client.headers.pop("Authorization")

    assert client.get(ME).status_code == 401
    assert client.get(ME, headers={"Authorization": "Bearer not-a-token"}).status_code == 401


def test_만료된_토큰은_거절된다(client: TestClient) -> None:
    body = signup(client).json()
    secret = get_settings().secret_key
    expired = create_access_token(body["user"]["id"], secret, timedelta(seconds=-1))

    assert decode_access_token(expired, secret) is None
    assert client.get(ME, headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_다른_키로_서명한_토큰은_거절된다(client: TestClient) -> None:
    body = signup(client).json()
    forged = create_access_token(body["user"]["id"], "x" * 40, timedelta(hours=1))

    assert client.get(ME, headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_쓰기는_로그인해야_하고_조회는_로그인_없이_된다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    movie = client.post("/api/v1/movies", json={"title": "기생충"}, headers=admin_headers).json()
    client.headers.pop("Authorization")

    assert client.get("/api/v1/movies").status_code == 200
    assert client.get("/api/v1/reviews").status_code == 200
    assert client.post("/api/v1/movies", json={"title": "인터스텔라"}).status_code == 401
    assert client.delete(f"/api/v1/movies/{movie['id']}").status_code == 401
    review = {"movie_id": movie["id"], "content": "정말 재밌게 봤어요"}
    assert client.post("/api/v1/reviews", json=review).status_code == 401
    assert client.post("/api/v1/tmdb/import/496243").status_code == 401
    assert client.post("/api/v1/tmdb/import-bulk", json={"count": 1}).status_code == 401


def test_리뷰_작성자는_로그인한_닉네임이다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    movie = client.post("/api/v1/movies", json={"title": "기생충"}, headers=admin_headers).json()

    review = client.post(
        "/api/v1/reviews",
        json={"movie_id": movie["id"], "author_name": "남의이름", "content": "정말 재밌게 봤어요"},
    ).json()

    assert review["author_name"] == "테스터"


def test_관리자_닉네임은_회원가입할_수_없다(client: TestClient) -> None:
    response = signup(client, nickname="관리자")

    assert response.status_code == 409
    assert response.json()["detail"] == "사용할 수 없는 닉네임입니다"


def test_로그인과_내_정보에_관리자_여부가_포함된다(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    normal_me = client.get(ME).json()
    admin_me = client.get(ME, headers=admin_headers).json()
    admin_login = client.post(LOGIN, json={"nickname": "관리자", "password": "pass1234"}).json()

    assert normal_me["is_admin"] is False
    assert admin_me["is_admin"] is True
    assert admin_login["user"]["is_admin"] is True
