"""백엔드(FastAPI) 호출 클라이언트.

화면 코드는 HTTP를 직접 다루지 않고 이 클래스만 쓴다. 실패는 모두 ApiError로 바꿔서
화면이 사용자에게 보여 줄 문장 하나만 받도록 한다.
"""

from datetime import date
from typing import Any, TypedDict, cast

import httpx

API_PREFIX = "/api/v1"
ALL_MOVIES_PAGE = 100  # 백엔드가 한 번에 주는 최대 편수


class Movie(TypedDict):
    id: int
    title: str
    release_date: str | None
    director: str | None
    poster_url: str | None
    overview: str | None
    tmdb_id: int | None
    genres: list[str]
    rating: float | None
    review_count: int
    created_at: str


class SimilarMovie(Movie):
    similarity: float  # 0~1


class TmdbItem(TypedDict):
    tmdb_id: int
    title: str
    release_date: str | None
    poster_url: str | None
    registered: bool
    movie_id: int | None


class GenreCount(TypedDict):
    name: str
    movie_count: int


class Sentiment(TypedDict):
    label: str  # positive | neutral | negative
    positive_prob: float
    score: float
    model_version: str


class Review(TypedDict):
    id: int
    comment_count: int
    movie_id: int
    movie_title: str | None
    author_name: str
    content: str
    sentiment: Sentiment
    created_at: str
    removed: bool


class User(TypedDict):
    id: int
    nickname: str
    is_admin: bool


class AuthResult(TypedDict):
    access_token: str
    token_type: str
    user: User


class ReportResult(TypedDict):
    report_count: int
    removed: bool


class Comment(TypedDict):
    id: int
    review_id: int
    parent_id: int | None
    author_name: str
    content: str
    is_deleted: bool
    is_mine: bool  # 백엔드가 로그인한 사용자를 보고 정해 준다. 화면은 이 값만 믿고 버튼을 보여 준다
    removed_by_report: bool  # 신고가 쌓여 삭제 처리된 댓글 (is_deleted도 True)
    reported_by_me: bool  # 내가 이미 신고한 댓글
    created_at: str
    updated_at: str | None
    replies: list["Comment"]


class BulkImportResult(TypedDict):
    imported: list[Movie]
    skipped: int
    failed: int


class ApiError(Exception):
    """백엔드 호출 실패. str(error)는 사용자에게 그대로 보여 줄 수 있는 문장이다."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def error_message(response: httpx.Response) -> str:
    """오류 응답에서 사용자에게 보여 줄 문장을 꺼낸다."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list) and detail:  # FastAPI 입력값 검증(422)은 목록으로 온다
        first = detail[0]
        field = ".".join(str(part) for part in first.get("loc", [])[1:])
        return f"입력값을 확인해 주세요 ({field}): {first.get('msg', '')}".strip()
    return f"요청에 실패했습니다 (HTTP {response.status_code})"


BULK_TIMEOUT = 120.0  # 일괄 가져오기는 영화마다 TMDB를 불러서 오래 걸린다


class CineMoodApi:
    def __init__(
        self,
        base_url: str,
        client_id: str,
        client: httpx.Client | None = None,
        timeout: float = 10.0,
    ) -> None:
        # 테스트에서는 FastAPI TestClient(httpx.Client의 하위 클래스)를 넣는다
        self._client = client or httpx.Client(base_url=base_url, timeout=timeout)
        # 백엔드는 이 헤더로 접속자를 구분해 속도 제한을 건다
        self.client_id = client_id
        self.token: str | None = None  # 로그인하면 채워지고, 요청마다 Authorization 헤더로 보낸다

    @property
    def _headers(self) -> dict[str, str]:
        headers = {"X-Client-Id": self.client_id}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._client.request(method, path, headers=self._headers, **kwargs)
        except httpx.HTTPError as exc:
            raise ApiError("서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요") from exc
        if response.is_error:
            raise ApiError(error_message(response), response.status_code)
        return response

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._send(method, path, **kwargs)
        if response.status_code == 204:
            return None
        return response.json()

    def health(self) -> dict[str, Any]:
        return cast(dict[str, Any], self._request("GET", "/health"))

    def list_movies(
        self,
        query: str | None = None,
        sort: str = "latest",
        genre: str | None = None,
        limit: int = 50,
        skip: int = 0,
    ) -> list[Movie]:
        params: dict[str, str | int] = {"sort": sort, "limit": limit, "skip": skip}
        if query:
            params["q"] = query
        if genre:
            params["genre"] = genre
        return cast(list[Movie], self._request("GET", f"{API_PREFIX}/movies", params=params))

    def list_all_movies(self) -> list[Movie]:
        """등록된 영화를 전부 가져온다. 서버가 한 번에 주는 100편씩 끝까지 넘긴다."""
        movies: list[Movie] = []
        while True:
            page = self.list_movies(limit=ALL_MOVIES_PAGE, skip=len(movies))
            movies.extend(page)
            if len(page) < ALL_MOVIES_PAGE:
                return movies

    def list_genres(self) -> list[GenreCount]:
        return cast(list[GenreCount], self._request("GET", f"{API_PREFIX}/genres"))

    def create_movie(self, payload: dict[str, Any]) -> Movie:
        return cast(Movie, self._request("POST", f"{API_PREFIX}/movies", json=payload))

    def delete_movie(self, movie_id: int) -> None:
        self._request("DELETE", f"{API_PREFIX}/movies/{movie_id}")

    def list_watchlist(self) -> list[Movie]:
        return cast(list[Movie], self._request("GET", f"{API_PREFIX}/watchlist"))

    def add_watchlist(self, movie_id: int) -> Movie:
        return cast(Movie, self._request("PUT", f"{API_PREFIX}/watchlist/{movie_id}"))

    def remove_watchlist(self, movie_id: int) -> None:
        self._request("DELETE", f"{API_PREFIX}/watchlist/{movie_id}")

    def search_tmdb(self, query: str) -> list[TmdbItem]:
        return cast(
            list[TmdbItem],
            self._request("GET", f"{API_PREFIX}/tmdb/search", params={"q": query}),
        )

    def discover_tmdb(self, genre: str, page: int = 1) -> list[TmdbItem]:
        return cast(
            list[TmdbItem],
            self._request(
                "GET", f"{API_PREFIX}/tmdb/discover", params={"genre": genre, "page": page}
            ),
        )

    def import_tmdb(self, tmdb_id: int) -> Movie:
        return cast(Movie, self._request("POST", f"{API_PREFIX}/tmdb/import/{tmdb_id}"))

    def import_bulk(self, category: str, genres: list[str], count: int) -> BulkImportResult:
        """TMDB 영화를 여러 편 가져온다. 영화마다 TMDB를 부르므로 시간 제한을 넉넉히 준다."""
        payload = {"category": category, "genres": genres, "count": count}
        return cast(
            BulkImportResult,
            self._request(
                "POST", f"{API_PREFIX}/tmdb/import-bulk", json=payload, timeout=BULK_TIMEOUT
            ),
        )

    def signup(self, nickname: str, password: str) -> AuthResult:
        payload = {"nickname": nickname, "password": password}
        return cast(AuthResult, self._request("POST", f"{API_PREFIX}/auth/signup", json=payload))

    def login(self, nickname: str, password: str) -> AuthResult:
        payload = {"nickname": nickname, "password": password}
        return cast(AuthResult, self._request("POST", f"{API_PREFIX}/auth/login", json=payload))

    def me(self) -> User:
        """지금 토큰이 유효한지 확인하고 로그인한 사용자를 돌려준다. 아니면 401 ApiError."""
        return cast(User, self._request("GET", f"{API_PREFIX}/auth/me"))

    def create_review(self, movie_id: int, content: str) -> Review:
        payload = {"movie_id": movie_id, "content": content}
        return cast(Review, self._request("POST", f"{API_PREFIX}/reviews", json=payload))

    def update_review(self, review_id: int, content: str) -> Review:
        payload = {"content": content}
        return cast(
            Review, self._request("PATCH", f"{API_PREFIX}/reviews/{review_id}", json=payload)
        )

    def delete_review(self, review_id: int) -> None:
        self._request("DELETE", f"{API_PREFIX}/reviews/{review_id}")

    def list_reviews(self, limit: int = 10, movie_id: int | None = None) -> list[Review]:
        params: dict[str, int] = {"limit": limit}
        if movie_id is not None:
            params["movie_id"] = movie_id
        return cast(list[Review], self._request("GET", f"{API_PREFIX}/reviews", params=params))

    def list_reviews_filtered(
        self, movie_id: int | None, day: date | None, query: str | None, limit: int
    ) -> tuple[list[Review], int]:
        """최신순 리뷰를 limit개 가져온다. 영화·날짜·제목으로 거른다. (리뷰들, 전체 수)"""
        params: dict[str, str | int] = {"limit": limit}
        if query and query.strip():
            params["q"] = query.strip()
        if movie_id is not None:
            params["movie_id"] = movie_id
        if day is not None:
            params["day"] = day.isoformat()
        response = self._send("GET", f"{API_PREFIX}/reviews", params=params)
        total = int(response.headers.get("X-Total-Count", 0))
        return cast(list[Review], response.json()), total

    def remove_review(self, review_id: int) -> Review:
        """관리자가 리뷰를 신고 처리해 가린다."""
        return cast(Review, self._request("POST", f"{API_PREFIX}/reviews/{review_id}/remove"))

    def list_reviews_page(
        self, movie_id: int, sort: str = "latest", page: int = 1, page_size: int = 5
    ) -> tuple[list[Review], int]:
        """한 영화의 리뷰를 한 페이지만 가져온다. (이 페이지의 리뷰들, 전체 리뷰 수)"""
        params: dict[str, str | int] = {
            "movie_id": movie_id,
            "sort": sort,
            "skip": (page - 1) * page_size,
            "limit": page_size,
        }
        response = self._send("GET", f"{API_PREFIX}/reviews", params=params)
        total = int(response.headers.get("X-Total-Count", 0))
        return cast(list[Review], response.json()), total

    def list_my_reviews_page(self, page: int = 1, page_size: int = 10) -> tuple[list[Review], int]:
        """내가 쓴 리뷰를 한 페이지만 가져온다. (이 페이지의 리뷰들, 전체 리뷰 수)"""
        params: dict[str, int] = {
            "skip": (page - 1) * page_size,
            "limit": page_size,
        }
        response = self._send("GET", f"{API_PREFIX}/reviews/mine", params=params)
        total = int(response.headers.get("X-Total-Count", 0))
        return cast(list[Review], response.json()), total

    def get_movie(self, movie_id: int) -> Movie:
        return cast(Movie, self._request("GET", f"{API_PREFIX}/movies/{movie_id}"))

    def list_similar(self, movie_id: int, limit: int = 6) -> list[SimilarMovie]:
        """비슷한 영화. 덤 기능이라 실패하면 조용히 빈 목록으로 친다."""
        try:
            data = self._request(
                "GET", f"{API_PREFIX}/movies/{movie_id}/similar", params={"limit": limit}
            )
        except ApiError:
            return []
        return cast(list[SimilarMovie], data)

    def get_trailer(self, movie_id: int) -> str | None:
        """예고편 유튜브 주소. 예고편은 덤이라서 실패하면 조용히 없는 것으로 친다."""
        try:
            data = self._request("GET", f"{API_PREFIX}/movies/{movie_id}/trailer")
        except ApiError:
            return None
        url = data.get("url")
        return str(url) if url else None

    def list_comments(self, review_id: int) -> list[Comment]:
        return cast(
            list[Comment], self._request("GET", f"{API_PREFIX}/reviews/{review_id}/comments")
        )

    def create_comment(self, review_id: int, content: str, parent_id: int | None = None) -> Comment:
        payload = {"content": content, "parent_id": parent_id}
        return cast(
            Comment,
            self._request("POST", f"{API_PREFIX}/reviews/{review_id}/comments", json=payload),
        )

    def update_comment(self, comment_id: int, content: str) -> Comment:
        return cast(
            Comment,
            self._request(
                "PATCH", f"{API_PREFIX}/comments/{comment_id}", json={"content": content}
            ),
        )

    def delete_comment(self, comment_id: int) -> None:
        self._request("DELETE", f"{API_PREFIX}/comments/{comment_id}")

    def report_comment(self, comment_id: int) -> ReportResult:
        return cast(
            ReportResult, self._request("POST", f"{API_PREFIX}/comments/{comment_id}/report")
        )
