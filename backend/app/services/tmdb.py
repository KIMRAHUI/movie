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

# 한국어(ko-KR)로 받은 TMDB 장르 이름 → 장르 id. 화면의 장르 목록과 같은 이름을 쓴다.
GENRE_IDS: dict[str, int] = {
    "액션": 28, "모험": 12, "애니메이션": 16, "코미디": 35, "범죄": 80, "다큐멘터리": 99,
    "드라마": 18, "가족": 10751, "판타지": 14, "역사": 36, "공포": 27, "음악": 10402,
    "미스터리": 9648, "로맨스": 10749, "SF": 878, "스릴러": 53, "전쟁": 10752, "서부": 37,
}  # fmt: skip
CATEGORY_PATHS = {
    "popular": "/movie/popular",
    "top_rated": "/movie/top_rated",
    "now_playing": "/movie/now_playing",
}


class TmdbError(Exception):
    """TMDB 호출에 실패했을 때 (네트워크 오류, 인증 오류 등)."""


class TmdbNotFoundError(TmdbError):
    """TMDB에 없는 영화 id."""


class TmdbSearchItem(BaseModel):
    tmdb_id: int
    title: str
    release_date: date | None = None
    poster_url: str | None = None
    registered: bool = False  # 우리 DB에 이미 있는 영화인지 (TMDB에서 온 값이 아니라 API가 채운다)
    movie_id: int | None = None  # 이미 등록된 영화면 우리 DB의 id (삭제할 때 쓴다)


class MovieCatalog(Protocol):
    """영화 정보 출처. 테스트에서는 가짜 구현으로 바꿔 끼운다."""

    def search(self, query: str) -> list[TmdbSearchItem]: ...

    def get_movie(self, tmdb_id: int) -> MovieCreate: ...

    def discover(
        self, category: str, genre: str | None = None, page: int = 1
    ) -> list[TmdbSearchItem]: ...

    def get_trailer(self, tmdb_id: int) -> str | None: ...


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


def pick_trailer(videos: list[dict[str, Any]]) -> str | None:
    """유튜브 예고편 중 공식 예고편을 먼저, 없으면 첫 번째를 고른다."""
    trailers = [v for v in videos if v.get("site") == "YouTube" and v.get("type") == "Trailer"]
    if not trailers:
        return None
    best = next((v for v in trailers if v.get("official")), trailers[0])
    return f"https://www.youtube.com/watch?v={best['key']}"


def to_search_item(item: dict[str, Any]) -> TmdbSearchItem:
    return TmdbSearchItem(
        tmdb_id=item["id"],
        title=item["title"],
        release_date=parse_date(item.get("release_date")),
        poster_url=poster_url(item.get("poster_path")),
    )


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
        return [to_search_item(item) for item in data.get("results", [])]

    def discover(
        self, category: str, genre: str | None = None, page: int = 1
    ) -> list[TmdbSearchItem]:
        """인기·평점·상영작 목록, 또는 장르별 인기 영화를 한 페이지(20편) 가져온다."""
        if genre is not None:
            data = self._get(
                "/discover/movie",
                with_genres=str(GENRE_IDS[genre]),
                sort_by="popularity.desc",
                page=str(page),
                **{"vote_count.gte": "200"},  # 투표가 거의 없는 무명 영화는 제외
            )
        elif category == "now_playing":
            data = self._get(CATEGORY_PATHS[category], page=str(page), region="KR")
        else:
            data = self._get(CATEGORY_PATHS[category], page=str(page))
        return [to_search_item(item) for item in data.get("results", [])]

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

    def get_trailer(self, tmdb_id: int) -> str | None:
        """예고편 유튜브 주소. 한국어 영상이 없는 영화가 많아서 영어로 한 번 더 찾는다."""
        for language in ("ko-KR", "en-US"):
            data = self._get(f"/movie/{tmdb_id}/videos", language=language)
            url = pick_trailer(data.get("results", []))
            if url is not None:
                return url
        return None
