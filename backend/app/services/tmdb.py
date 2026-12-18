"""TMDB 영화 정보 클라이언트. 검색 결과와 상세 정보를 우리 서비스의 영화 형식으로 바꿔 준다."""

import logging
from datetime import date
from typing import Any, Protocol

import httpx
from pydantic import BaseModel

from backend.app.models import MovieCreate

logger = logging.getLogger(__name__)

BASE_URL = "https://api.themoviedb.org/3"
IMAGE_BASE_URL = "https://image.tmdb.org/t/p/w500"


class TmdbError(Exception):
    """TMDB 호출에 실패했을 때 (네트워크 오류, 인증 오류 등)."""


class TmdbNotFoundError(TmdbError):
    """TMDB에 없는 영화 id."""


class TmdbSearchItem(BaseModel):
    tmdb_id: int
    title: str
    release_date: date | None = None
    poster_url: str | None = None


class MovieCatalog(Protocol):
    """영화 정보 출처. 테스트에서는 가짜 구현으로 바꿔 끼운다."""

    def search(self, query: str) -> list[TmdbSearchItem]: ...

    def get_movie(self, tmdb_id: int) -> MovieCreate: ...


def parse_date(value: str | None) -> date | None:
    """TMDB는 개봉일이 없으면 빈 문자열을 준다."""
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def poster_url(path: str | None) -> str | None:
    return f"{IMAGE_BASE_URL}{path}" if path else None


class TmdbClient:
    def __init__(self, token: str, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(
            base_url=BASE_URL,
            headers={"Authorization": f"Bearer {token}"},
            timeout=10.0,
        )

    def close(self) -> None:
        self._client.close()

    def _get(self, path: str, **params: str) -> dict[str, Any]:
        try:
            response = self._client.get(path, params={"language": "ko-KR", **params})
        except httpx.HTTPError as exc:
            logger.warning("TMDB 연결 실패: %s %s", path, exc)
            raise TmdbError("TMDB 서버에 연결할 수 없습니다") from exc
        if response.status_code == 404:
            raise TmdbNotFoundError(path)
        if response.is_error:
            logger.warning("TMDB 오류 응답: %s -> %d", path, response.status_code)
            raise TmdbError(f"TMDB 오류 응답 ({response.status_code})")
        data: dict[str, Any] = response.json()
        return data

    def search(self, query: str) -> list[TmdbSearchItem]:
        data = self._get("/search/movie", query=query)
        return [
            TmdbSearchItem(
                tmdb_id=item["id"],
                title=item["title"],
                release_date=parse_date(item.get("release_date")),
                poster_url=poster_url(item.get("poster_path")),
            )
            for item in data.get("results", [])
        ]

    def get_movie(self, tmdb_id: int) -> MovieCreate:
        data = self._get(f"/movie/{tmdb_id}", append_to_response="credits")
        crew = data.get("credits", {}).get("crew", [])
        director = next((p["name"] for p in crew if p.get("job") == "Director"), None)
        return MovieCreate(
            title=data["title"],
            release_date=parse_date(data.get("release_date")),
            director=director,
            genres=[g["name"] for g in data.get("genres", [])],
            poster_url=poster_url(data.get("poster_path")),
            overview=data.get("overview") or None,
            tmdb_id=data["id"],
        )
