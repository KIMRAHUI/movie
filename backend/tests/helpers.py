"""테스트에서 쓰는 로그인 도우미."""

from fastapi.testclient import TestClient

PASSWORD = "pass1234"


def auth_headers(client: TestClient, nickname: str, client_id: str = "setup") -> dict[str, str]:
    """닉네임으로 가입(이미 있으면 로그인)하고 Authorization 헤더를 돌려준다.

    요청 제한 테스트에서 가입 요청이 제한 횟수를 쓰지 않도록, 가입은 별도 X-Client-Id로 보낸다.
    """
    body = {"nickname": nickname, "password": PASSWORD}
    other = {"X-Client-Id": client_id}
    response = client.post("/api/v1/auth/signup", json=body, headers=other)
    if response.status_code == 409:
        response = client.post("/api/v1/auth/login", json=body, headers=other)
    token: str = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
