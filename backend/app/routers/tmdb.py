"""TMDB 연동 API: 영화 검색, 선택한 영화를 우리 DB로 가져오기."""

import logging
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import Session, col, select

from backend.app.db import SessionDep
from backend.app.deps import CatalogDep, get_admin_user
from backend.app.models import BulkImportRequest, BulkImportResult, Movie, MovieRead
from backend.app.routers.movies import create_movie
from backend.app.services.tmdb import (
    GENRE_IDS,
    MovieCatalog,
    TmdbError,
    TmdbNotFoundError,
    TmdbSearchItem,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tmdb", tags=["tmdb"])

MAX_PAGES_PER_GROUP = 3  # 새 영화를 못 채워도 그룹마다 이 페이지 수까지만 넘겨 본다
MAX_TOTAL_IMPORT = 30  # 한 번의 요청으로 새로 등록할 수 있는 최대 편수


def mark_registered(session: Session, items: list[TmdbSearchItem]) -> list[TmdbSearchItem]:
    """우리 DB에 이미 있는 영화에 registered=True를 표시한다.

    TMDB id가 같거나, 직접 등록한 영화처럼 제목과 개봉일이 같으면 이미 등록된 것으로 본다
    (영화 등록 API가 중복으로 거절하는 기준과 같다).
    """
    id_by_tmdb: dict[int, int] = {}
    id_by_key: dict[tuple[str, date | None], int] = {}
    for movie_id, tmdb_id, title, released in session.exec(
        select(col(Movie.id), col(Movie.tmdb_id), col(Movie.title), col(Movie.release_date))
    ):
        if movie_id is None:
            continue
        if tmdb_id is not None:
            id_by_tmdb[tmdb_id] = movie_id
        id_by_key[(title, released)] = movie_id
    marked: list[TmdbSearchItem] = []
    for item in items:
        found = id_by_tmdb.get(item.tmdb_id) or id_by_key.get((item.title, item.release_date))
        marked.append(item.model_copy(update={"registered": found is not None, "movie_id": found}))
    return marked


@router.get(
    "/search",
    response_model=list[TmdbSearchItem],
    summary="TMDB 영화 검색",
    description="제목으로 TMDB에서 영화를 검색합니다. 아직 우리 DB에 저장되지는 않습니다. "
    "이미 등록된 영화는 registered가 true이고 movie_id에 우리 DB의 id가 들어 있습니다.",
    responses={502: {"description": "TMDB 호출 실패"}, 503: {"description": "TMDB 키 미설정"}},
)
def search_tmdb(
    q: Annotated[str, Query(min_length=1, max_length=100, description="검색어")],
    session: SessionDep,
    catalog: CatalogDep,
) -> list[TmdbSearchItem]:
    try:
        items = catalog.search(q)
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    return mark_registered(session, items)


@router.get(
    "/discover",
    response_model=list[TmdbSearchItem],
    summary="TMDB 영화 둘러보기",
    description="장르별(또는 인기·평점·상영작) 인기 영화를 한 페이지(최대 20편) 보여 줍니다. "
    "아직 우리 DB에 저장되지는 않고, 이미 등록된 영화는 registered가 true이고 "
    "movie_id에 우리 DB의 id가 들어 있습니다.",
    responses={
        422: {"description": "알 수 없는 장르이거나 잘못된 페이지"},
        502: {"description": "TMDB 호출 실패"},
        503: {"description": "TMDB 키 미설정"},
    },
)
def discover_tmdb(
    session: SessionDep,
    catalog: CatalogDep,
    genre: Annotated[
        str | None, Query(description="장르 이름(예: 액션). 주면 category는 무시")
    ] = None,
    category: Annotated[
        Literal["popular", "top_rated", "now_playing"], Query(description="genre가 없을 때의 종류")
    ] = "popular",
    page: Annotated[int, Query(ge=1, le=20, description="페이지(한 페이지 20편)")] = 1,
) -> list[TmdbSearchItem]:
    if genre is not None and genre not in GENRE_IDS:
        raise HTTPException(422, detail=f"알 수 없는 장르입니다: {genre}")
    try:
        items = catalog.discover(category, genre, page)
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    return mark_registered(session, items)


@router.post(
    "/import/{tmdb_id}",
    response_model=MovieRead,
    status_code=status.HTTP_201_CREATED,
    summary="TMDB 영화를 내 DB에 등록",
    description="TMDB id로 상세 정보(감독·장르·포스터)를 가져와 영화로 등록합니다(관리자 전용).",
    dependencies=[Depends(get_admin_user)],
    responses={
        401: {"description": "로그인 필요"},
        403: {"description": "관리자 권한 필요"},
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


@router.post(
    "/import-bulk",
    response_model=BulkImportResult,
    status_code=status.HTTP_201_CREATED,
    summary="TMDB 영화 여러 편 한 번에 가져오기",
    description="인기·평점·상영작 목록, 또는 장르별 인기 영화를 한꺼번에 등록합니다. "
    "이미 등록된 영화와 포스터가 없는 영화는 건너뛰고 다음 영화로 채웁니다. "
    f"한 번에 새로 등록하는 영화는 최대 {MAX_TOTAL_IMPORT}편입니다. 관리자만 사용할 수 있습니다.",
    dependencies=[Depends(get_admin_user)],
    responses={
        401: {"description": "로그인 필요"},
        403: {"description": "관리자 권한 필요"},
        422: {"description": "알 수 없는 장르이거나 한 번에 가져올 수 있는 편수 초과"},
        502: {"description": "TMDB 호출 실패"},
        503: {"description": "TMDB 키 미설정"},
    },
)
def import_bulk(
    payload: BulkImportRequest, session: SessionDep, catalog: CatalogDep
) -> BulkImportResult:
    unknown = [name for name in payload.genres if name not in GENRE_IDS]
    if unknown:
        raise HTTPException(
            422,
            detail=f"알 수 없는 장르입니다: {', '.join(unknown)}",
        )
    groups: list[str | None] = list(payload.genres) or [None]
    if payload.count * len(groups) > MAX_TOTAL_IMPORT:
        raise HTTPException(
            422,
            detail=f"한 번에 최대 {MAX_TOTAL_IMPORT}편까지 가져올 수 있습니다",
        )

    known_ids = {
        tmdb_id for tmdb_id in session.exec(select(Movie.tmdb_id)).all() if tmdb_id is not None
    }
    imported: list[MovieRead] = []
    skipped = failed = 0
    for genre in groups:
        added, group_skipped, group_failed = import_group(
            session, catalog, payload.category, genre, payload.count, known_ids
        )
        imported.extend(added)
        skipped += group_skipped
        failed += group_failed
    logger.info(
        "TMDB 일괄 가져오기: 등록 %d편, 건너뜀 %d편, 실패 %d편", len(imported), skipped, failed
    )
    return BulkImportResult(imported=imported, skipped=skipped, failed=failed)


def import_group(
    session: Session,
    catalog: MovieCatalog,
    category: str,
    genre: str | None,
    count: int,
    known_ids: set[int],
) -> tuple[list[MovieRead], int, int]:
    """한 그룹(카테고리 또는 장르)에서 새 영화를 count편 채울 때까지 페이지를 넘기며 등록한다."""
    added: list[MovieRead] = []
    skipped = failed = 0
    for page in range(1, MAX_PAGES_PER_GROUP + 1):
        try:
            items = catalog.discover(category, genre, page)
        except TmdbError as exc:
            if not added and page == 1:  # 처음부터 실패하면 오류로 알린다
                raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
            return added, skipped, failed  # 일부라도 가져왔으면 거기까지 결과를 돌려준다
        if not items:
            break
        for item in items:
            if item.tmdb_id in known_ids or item.poster_url is None:
                skipped += 1
                continue
            try:
                movie = create_movie(catalog.get_movie(item.tmdb_id), session)
            except TmdbError:
                failed += 1
                continue
            except HTTPException:  # 같은 제목·개봉일로 이미 등록된 영화(409)
                skipped += 1
                continue
            known_ids.add(item.tmdb_id)
            added.append(movie)
            if len(added) >= count:
                return added, skipped, failed
    return added, skipped, failed
