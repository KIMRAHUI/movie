"""TMDB 연동 API: 영화 검색, 선택한 영화를 우리 DB로 가져오기."""

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlmodel import select

from backend.app.db import SessionDep
from backend.app.deps import CatalogDep
from backend.app.models import Movie, MovieRead
from backend.app.routers.movies import create_movie
from backend.app.services.tmdb import TmdbError, TmdbNotFoundError, TmdbSearchItem

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tmdb", tags=["tmdb"])


@router.get(
    "/search",
    response_model=list[TmdbSearchItem],
    summary="TMDB 영화 검색",
    description="제목으로 TMDB에서 영화를 검색합니다. 아직 우리 DB에 저장되지는 않습니다.",
    responses={502: {"description": "TMDB 호출 실패"}, 503: {"description": "TMDB 키 미설정"}},
)
def search_tmdb(
    q: Annotated[str, Query(min_length=1, max_length=100, description="검색어")],
    catalog: CatalogDep,
) -> list[TmdbSearchItem]:
    try:
        return catalog.search(q)
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.post(
    "/import/{tmdb_id}",
    response_model=MovieRead,
    status_code=status.HTTP_201_CREATED,
    summary="TMDB 영화를 내 DB에 등록",
    description="TMDB id로 상세 정보(감독·장르·포스터)를 가져와 영화로 등록합니다.",
    responses={
        404: {"description": "TMDB에 없는 영화"},
        409: {"description": "이미 등록된 영화"},
        502: {"description": "TMDB 호출 실패"},
    },
)
def import_movie(tmdb_id: int, session: SessionDep, catalog: CatalogDep) -> MovieRead:
    if session.exec(select(Movie).where(Movie.tmdb_id == tmdb_id)).first() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="이미 등록된 영화입니다")
    try:
        payload = catalog.get_movie(tmdb_id)
    except TmdbNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="TMDB에 없는 영화입니다") from exc
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    return create_movie(payload, session)
