"""라우터에서 쓰는 공용 의존성."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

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
