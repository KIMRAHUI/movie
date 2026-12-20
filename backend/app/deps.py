"""라우터에서 쓰는 공용 의존성."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.app.config import get_settings
from backend.app.db import SessionDep
from backend.app.models import User
from backend.app.services.auth import decode_access_token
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


bearer_scheme = HTTPBearer(auto_error=False, description="로그인 응답의 access_token")


def get_optional_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    session: SessionDep,
) -> User | None:
    """토큰이 유효하면 로그인한 사용자, 아니면 None. 로그인 없이도 되는 조회에서 쓴다."""
    if credentials is None:
        return None
    user_id = decode_access_token(credentials.credentials, get_settings().secret_key)
    return session.get(User, user_id) if user_id is not None else None


OptionalUserDep = Annotated[User | None, Depends(get_optional_user)]


def get_current_user(user: OptionalUserDep) -> User:
    """로그인이 필요한 요청. 토큰이 없거나 틀렸거나 만료되었으면 401."""
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="로그인이 필요합니다",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def get_admin_user(user: CurrentUserDep) -> User:
    """관리자 권한이 필요한 요청. 관리자가 아니면 403."""
    if user.nickname not in get_settings().admin_nicknames:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="관리자만 사용할 수 있습니다")
    return user


AdminUserDep = Annotated[User, Depends(get_admin_user)]
