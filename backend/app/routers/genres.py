"""장르 API: 장르별 영화 수. 영화 목록 화면의 장르 줄을 만들 때 쓴다."""

from fastapi import APIRouter
from sqlalchemy import func
from sqlmodel import col, select

from backend.app.db import SessionDep
from backend.app.models import Genre, GenreRead, MovieGenreLink

router = APIRouter(prefix="/genres", tags=["genres"])


@router.get(
    "",
    response_model=list[GenreRead],
    summary="장르 목록 (영화 수 순)",
    description="영화가 한 편 이상 있는 장르를 영화 수가 많은 순으로 돌려줍니다.",
)
def list_genres(session: SessionDep) -> list[GenreRead]:
    movie_count = func.count()
    rows = session.exec(
        select(Genre.name, movie_count)
        .join(MovieGenreLink, col(MovieGenreLink.genre_id) == col(Genre.id))
        .group_by(col(Genre.name))
        .order_by(movie_count.desc(), col(Genre.name))
    ).all()
    return [GenreRead(name=name, movie_count=int(count)) for name, count in rows]
