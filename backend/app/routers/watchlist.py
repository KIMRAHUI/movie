"""영화 담기(보고싶어요) API: 담기, 빼기, 내가 담은 영화 목록 조회."""

import logging

from fastapi import APIRouter, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select

from backend.app.db import SessionDep
from backend.app.deps import CurrentUserDep
from backend.app.models import Movie, MovieRead, WatchlistItem
from backend.app.routers.movies import get_movie_or_404, rating_stats, to_movie_read

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/watchlist", tags=["watchlist"])


@router.get(
    "",
    response_model=list[MovieRead],
    summary="내가 담은 영화 목록",
    description="로그인한 사용자가 담은 영화를 최근 담은 순으로 돌려줍니다.",
    responses={401: {"description": "로그인 필요"}},
)
def list_watchlist(session: SessionDep, user: CurrentUserDep) -> list[MovieRead]:
    assert user.id is not None
    movies = list(
        session.exec(
            select(Movie)
            .join(WatchlistItem, col(WatchlistItem.movie_id) == col(Movie.id))
            .where(WatchlistItem.user_id == user.id)
            .order_by(col(WatchlistItem.created_at).desc(), col(WatchlistItem.id).desc())
        ).all()
    )
    stats = rating_stats(session, [movie.id for movie in movies if movie.id is not None])
    return [
        to_movie_read(movie, stats.get(movie.id) if movie.id is not None else None)
        for movie in movies
    ]


@router.put(
    "/{movie_id}",
    response_model=MovieRead,
    summary="영화 담기",
    description="보고싶은 영화 목록에 추가합니다(로그인 필요). "
    "이미 담은 영화여도 200을 돌려줍니다.",
    responses={
        401: {"description": "로그인 필요"},
        404: {"description": "영화 없음"},
    },
)
def add_watchlist(movie_id: int, session: SessionDep, user: CurrentUserDep) -> MovieRead:
    assert user.id is not None
    movie = get_movie_or_404(session, movie_id)
    existing = session.exec(
        select(WatchlistItem).where(
            WatchlistItem.user_id == user.id, WatchlistItem.movie_id == movie_id
        )
    ).first()
    if existing is None:
        session.add(WatchlistItem(user_id=user.id, movie_id=movie_id))
        try:
            session.commit()
        except IntegrityError:  # 동시에 같은 영화를 담은 경우에도 멱등 처리
            session.rollback()
        else:
            logger.info("영화 담기: user_id=%s movie_id=%s", user.id, movie_id)
    return to_movie_read(movie, rating_stats(session, [movie_id]).get(movie_id))


@router.delete(
    "/{movie_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="영화 담기 취소",
    description="보고싶은 영화 목록에서 뺍니다(로그인 필요). 담지 않은 영화여도 204를 돌려줍니다.",
    responses={401: {"description": "로그인 필요"}},
)
def remove_watchlist(movie_id: int, session: SessionDep, user: CurrentUserDep) -> None:
    assert user.id is not None
    item = session.exec(
        select(WatchlistItem).where(
            WatchlistItem.user_id == user.id, WatchlistItem.movie_id == movie_id
        )
    ).first()
    if item is not None:
        session.delete(item)
        session.commit()
        logger.info("영화 담기 취소: user_id=%s movie_id=%s", user.id, movie_id)
