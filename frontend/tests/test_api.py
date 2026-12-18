import httpx
import pytest

from frontend.api import ApiError, CineMoodApi


def test_api_sends_client_id_header() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["client_id"] = request.headers["x-client-id"]
        return httpx.Response(200, json=[])

    client = httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))
    CineMoodApi("http://test", client_id="abc123", client=client).list_movies()

    assert seen["client_id"] == "abc123"


def test_api_turns_error_response_into_message() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"detail": "이미 등록된 영화입니다"})

    client = httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))
    api = CineMoodApi("http://test", client_id="x", client=client)

    with pytest.raises(ApiError, match="이미 등록된 영화입니다") as info:
        api.import_tmdb(1)
    assert info.value.status_code == 409


def test_api_formats_validation_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        detail = [{"loc": ["body", "poster_url"], "msg": "형식이 올바르지 않습니다"}]
        return httpx.Response(422, json={"detail": detail})

    client = httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))

    with pytest.raises(ApiError, match="poster_url"):
        CineMoodApi("http://test", client_id="x", client=client).create_movie({})


def test_api_reports_connection_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))

    with pytest.raises(ApiError, match="서버에 연결할 수 없습니다"):
        CineMoodApi("http://test", client_id="x", client=client).health()
