"""라우터에서 쓰는 공용 의존성."""

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from backend.app.services.guard import DuplicateGuard
from backend.app.services.sentiment import CachedSentimentAnalyzer
from backend.app.services.tmdb import MovieCatalog


def get_sentiment(request: Request) -> CachedSentimentAnalyzer:
    """lifespan에서 한 번 로드해 app.state에 둔 감성 분석기를 꺼낸다."""
    analyzer: CachedSentimentAnalyzer = request.app.state.sentiment
    return analyzer


SentimentDep = Annotated[CachedSentimentAnalyzer, Depends(get_sentiment)]


def get_catalog(request: Request) -> MovieCatalog:
    """TMDB 클라이언트. API 키가 없으면 503을 돌려준다."""
    catalog: MovieCatalog | None = request.app.state.tmdb
    if catalog is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="TMDB API 키가 설정되지 않았습니다"
        )
    return catalog


CatalogDep = Annotated[MovieCatalog, Depends(get_catalog)]


def get_duplicate_guard(request: Request) -> DuplicateGuard | None:
    """중복 리뷰 차단기. 방어를 끈 환경(테스트 등)에서는 None."""
    guard: DuplicateGuard | None = request.app.state.duplicates
    return guard


DuplicateGuardDep = Annotated[DuplicateGuard | None, Depends(get_duplicate_guard)]


def get_client_id(x_client_id: Annotated[str | None, Header()] = None) -> str | None:
    """요청한 사용자 식별자. 댓글을 누가 썼는지 가리는 데 쓴다 (없으면 None)."""
    return x_client_id[:64] if x_client_id else None


ClientIdDep = Annotated[str | None, Depends(get_client_id)]


def require_client_id(client_id: ClientIdDep) -> str:
    """쓰기 요청은 사용자를 알아야 한다. 헤더가 없으면 400."""
    if client_id is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="X-Client-Id 헤더가 필요합니다")
    return client_id


OwnerDep = Annotated[str, Depends(require_client_id)]
