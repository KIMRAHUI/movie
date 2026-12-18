"""영화 API: 등록, 전체/특정 조회, 삭제."""

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlmodel import Session, col, select

from backend.app.db import SessionDep
from backend.app.models import Genre, Movie, MovieCreate, MovieGenreLink, MovieRead

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/movies", tags=["movies"])


def to_movie_read(movie: Movie) -> MovieRead:
    """테이블 모델 → 응답 모델 변환 (장르는 이름 리스트로 펼친다)."""
    assert movie.id is not None
    return MovieRead(
        id=movie.id,
        title=movie.title,
        release_date=movie.release_date,
        director=movie.director,
        poster_url=movie.poster_url,
        overview=movie.overview,
        tmdb_id=movie.tmdb_id,
        genres=[genre.name for genre in movie.genres],
        created_at=movie.created_at,
    )


def get_or_create_genres(session: Session, names: list[str]) -> list[Genre]:
    """이미 있는 장르는 재사용하고 없는 장르만 새로 만든다."""
    existing = {g.name: g for g in session.exec(select(Genre).where(col(Genre.name).in_(names)))}
    genres: list[Genre] = []
    for name in names:
        genre = existing.get(name)
        if genre is None:
            genre = Genre(name=name)
            session.add(genre)
        genres.append(genre)
    return genres


def get_movie_or_404(session: Session, movie_id: int) -> Movie:
    movie = session.get(Movie, movie_id)
    if movie is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="영화를 찾을 수 없습니다")
    return movie


@router.post(
    "",
    response_model=MovieRead,
    status_code=status.HTTP_201_CREATED,
    summary="영화 등록",
    description="제목, 개봉일, 감독, 장르, 포스터 URL로 영화를 등록합니다. "
    "같은 제목·개봉일의 영화가 이미 있으면 409를 돌려줍니다.",
    responses={409: {"description": "이미 등록된 영화"}},
)
def create_movie(payload: MovieCreate, session: SessionDep) -> MovieRead:
    duplicate = session.exec(
        select(Movie).where(
            Movie.title == payload.title, Movie.release_date == payload.release_date
        )
    ).first()
    if duplicate is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="이미 등록된 영화입니다")

    movie = Movie.model_validate(payload, update={"genres": []})
    movie.genres = get_or_create_genres(session, payload.genres)
    session.add(movie)
    session.commit()
    session.refresh(movie)
    logger.info("영화 등록: id=%s title=%s", movie.id, movie.title)
    return to_movie_read(movie)


@router.get(
    "",
    response_model=list[MovieRead],
    summary="전체 영화 조회",
    description="최근 등록순으로 영화 목록을 돌려줍니다. 제목 검색(q)과 장르 필터를 지원합니다.",
)
def list_movies(
    session: SessionDep,
    q: Annotated[str | None, Query(description="제목 검색어 (부분 일치)")] = None,
    genre: Annotated[str | None, Query(description="장르 이름 (정확히 일치)")] = None,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[MovieRead]:
    stmt = select(Movie)
    if q:
        stmt = stmt.where(col(Movie.title).contains(q))
    if genre:
        stmt = stmt.join(MovieGenreLink).join(Genre).where(Genre.name == genre)
    stmt = (
        stmt.order_by(col(Movie.created_at).desc(), col(Movie.id).desc()).offset(skip).limit(limit)
    )
    return [to_movie_read(movie) for movie in session.exec(stmt).all()]


@router.get(
    "/{movie_id}",
    response_model=MovieRead,
    summary="특정 영화 조회",
    responses={404: {"description": "영화 없음"}},
)
def get_movie(movie_id: int, session: SessionDep) -> MovieRead:
    return to_movie_read(get_movie_or_404(session, movie_id))


@router.delete(
    "/{movie_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="특정 영화 삭제",
    description="영화를 삭제합니다. 연결된 장르 매핑도 함께 지워집니다.",
    responses={404: {"description": "영화 없음"}},
)
def delete_movie(movie_id: int, session: SessionDep) -> None:
    movie = get_movie_or_404(session, movie_id)
    session.delete(movie)
    session.commit()
    logger.info("영화 삭제: id=%s title=%s", movie_id, movie.title)
