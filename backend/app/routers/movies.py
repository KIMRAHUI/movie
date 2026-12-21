"""영화 API: 등록, 전체/특정 조회, 삭제, 영화별 리뷰·평점 조회."""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import ColumnElement, func
from sqlmodel import Session, col, select

from backend.app.db import SessionDep
from backend.app.deps import get_admin_user
from backend.app.models import (
    Genre,
    Movie,
    MovieCreate,
    MovieGenreLink,
    MovieRead,
    RatingRead,
    Review,
    ReviewRead,
    ReviewRemoval,
    SentimentLabel,
    SimilarMovieRead,
    TrailerRead,
)
from backend.app.routers.reviews import removed_review_ids, to_review_read
from backend.app.services.hangul import title_matches
from backend.app.services.similarity import MovieFeatures, rank_similar
from backend.app.services.tmdb import MovieCatalog, TmdbError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/movies", tags=["movies"])


def not_removed() -> ColumnElement[bool]:
    """관리자가 신고 처리해 가린 리뷰는 평점 계산에서 뺀다."""
    return col(Review.id).not_in(select(ReviewRemoval.review_id))


def rating_stats(session: Session, movie_ids: list[int]) -> dict[int, tuple[float, int]]:
    """영화별 (평균 감성 점수, 리뷰 수)를 한 번의 GROUP BY 쿼리로 구한다."""
    if not movie_ids:
        return {}
    rows = session.exec(
        select(Review.movie_id, func.avg(Review.sentiment_score), func.count())
        .where(col(Review.movie_id).in_(movie_ids), not_removed())
        .group_by(col(Review.movie_id))
    ).all()
    return {movie_id: (round(float(avg), 1), int(count)) for movie_id, avg, count in rows}


def to_movie_read(movie: Movie, stats: tuple[float, int] | None = None) -> MovieRead:
    """테이블 모델 → 응답 모델 변환 (장르는 이름 리스트로, 평점은 집계값으로)."""
    assert movie.id is not None
    rating, review_count = stats if stats else (None, 0)
    return MovieRead(
        id=movie.id,
        title=movie.title,
        release_date=movie.release_date,
        director=movie.director,
        poster_url=movie.poster_url,
        overview=movie.overview,
        tmdb_id=movie.tmdb_id,
        genres=[genre.name for genre in movie.genres],
        rating=rating,
        review_count=review_count,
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
    "관리자만 사용할 수 있습니다. "
    "같은 제목·개봉일의 영화가 이미 있으면 409를 돌려줍니다.",
    dependencies=[Depends(get_admin_user)],
    responses={
        401: {"description": "로그인 필요"},
        403: {"description": "관리자 권한 필요"},
        409: {"description": "이미 등록된 영화"},
    },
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
    description="영화 목록과 평균 평점을 돌려줍니다. 제목 검색(q), 장르 필터, 정렬을 지원합니다. "
    "정렬: latest(최근 등록순), rating(평점 높은 순), popular(리뷰 많은 순, 같으면 평점 높은 순).",
)
def list_movies(
    session: SessionDep,
    q: Annotated[str | None, Query(description="제목 검색어 (초성 가능)")] = None,
    genre: Annotated[str | None, Query(description="장르 이름 (정확히 일치)")] = None,
    sort: Annotated[
        Literal["latest", "rating", "popular"], Query(description="정렬 기준")
    ] = "latest",
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[MovieRead]:
    stmt = select(Movie)
    if q and q.strip():
        matching = [
            movie_id
            for movie_id, title in session.exec(select(Movie.id, Movie.title)).all()
            if movie_id is not None and title_matches(q, title)
        ]
        stmt = stmt.where(col(Movie.id).in_(matching))
    if genre:
        stmt = stmt.join(MovieGenreLink).join(Genre).where(Genre.name == genre)
    movies = list(
        session.exec(stmt.order_by(col(Movie.created_at).desc(), col(Movie.id).desc())).all()
    )

    stats = rating_stats(session, [m.id for m in movies if m.id is not None])
    results = [to_movie_read(m, stats.get(m.id) if m.id is not None else None) for m in movies]
    if sort == "rating":
        # 평점 없는 영화는 뒤로 (영화 수가 수백 편 수준이라 메모리 정렬로 충분)
        results.sort(key=lambda m: (m.rating is None, -(m.rating or 0)))
    elif sort == "popular":
        # 인기 = 리뷰가 많은 순. 리뷰 수가 같으면 평점이 높은 영화를 앞에 둔다
        results.sort(key=lambda m: (-m.review_count, -(m.rating or 0)))
    return results[skip : skip + limit]


@router.get(
    "/{movie_id}",
    response_model=MovieRead,
    summary="특정 영화 조회",
    responses={404: {"description": "영화 없음"}},
)
def get_movie(movie_id: int, session: SessionDep) -> MovieRead:
    movie = get_movie_or_404(session, movie_id)
    return to_movie_read(movie, rating_stats(session, [movie_id]).get(movie_id))


@router.delete(
    "/{movie_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="특정 영화 삭제",
    description="영화를 삭제합니다(관리자 전용). 이 영화의 리뷰와 장르 매핑도 함께 지워집니다.",
    dependencies=[Depends(get_admin_user)],
    responses={
        401: {"description": "로그인 필요"},
        403: {"description": "관리자 권한 필요"},
        404: {"description": "영화 없음"},
    },
)
def delete_movie(movie_id: int, session: SessionDep) -> None:
    movie = get_movie_or_404(session, movie_id)
    session.delete(movie)
    session.commit()
    logger.info("영화 삭제: id=%s title=%s", movie_id, movie.title)


@router.get(
    "/{movie_id}/reviews",
    response_model=list[ReviewRead],
    tags=["reviews"],
    summary="특정 영화의 리뷰 조회",
    description="특정 영화의 리뷰를 최신순으로 돌려줍니다.",
    responses={404: {"description": "영화 없음"}},
)
def list_movie_reviews(
    movie_id: int,
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[ReviewRead]:
    movie = get_movie_or_404(session, movie_id)
    reviews = session.exec(
        select(Review)
        .where(Review.movie_id == movie_id)
        .order_by(col(Review.created_at).desc(), col(Review.id).desc())
        .offset(skip)
        .limit(limit)
    ).all()
    removed = removed_review_ids(session, (review.id for review in reviews if review.id))
    return [to_review_read(review, movie.title, 0, review.id in removed) for review in reviews]


@router.get(
    "/{movie_id}/rating",
    response_model=RatingRead,
    tags=["ratings"],
    summary="특정 영화의 평점 조회",
    description="평점 = 이 영화 리뷰들의 감성 점수(0~10) 평균. 긍정 리뷰 비율도 함께 돌려줍니다.",
    responses={404: {"description": "영화 없음"}},
)
def get_movie_rating(movie_id: int, session: SessionDep) -> RatingRead:
    get_movie_or_404(session, movie_id)
    labels = session.exec(
        select(Review.sentiment_label).where(Review.movie_id == movie_id, not_removed())
    ).all()
    stats = rating_stats(session, [movie_id]).get(movie_id)
    if not labels or stats is None:
        return RatingRead(movie_id=movie_id, rating=None, review_count=0, positive_ratio=None)
    positive = sum(1 for label in labels if label == SentimentLabel.POSITIVE)
    return RatingRead(
        movie_id=movie_id,
        rating=stats[0],
        review_count=stats[1],
        positive_ratio=round(positive / len(labels), 3),
    )


@router.get(
    "/{movie_id}/trailer",
    response_model=TrailerRead,
    summary="영화 예고편 조회",
    description="TMDB에서 예고편(유튜브) 주소를 찾아 돌려줍니다. 직접 등록한 영화이거나 "
    "TMDB 키가 없거나 예고편이 없으면 url이 null입니다.",
    responses={404: {"description": "영화 없음"}, 502: {"description": "TMDB 호출 실패"}},
)
def get_movie_trailer(movie_id: int, session: SessionDep, request: Request) -> TrailerRead:
    movie = get_movie_or_404(session, movie_id)
    catalog: MovieCatalog | None = request.app.state.tmdb
    if movie.tmdb_id is None or catalog is None:
        return TrailerRead(url=None)
    try:
        return TrailerRead(url=catalog.get_trailer(movie.tmdb_id))
    except TmdbError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.get(
    "/{movie_id}/similar",
    response_model=list[SimilarMovieRead],
    summary="비슷한 영화 추천",
    description="같은 장르가 많고, 줄거리가 비슷하고, 감독이 같은 영화일수록 점수가 높습니다 "
    "(장르 0.5 + 줄거리 0.4 + 감독 0.1). 비슷한 영화가 없으면 빈 목록입니다.",
    responses={404: {"description": "영화 없음"}},
)
def get_similar_movies(
    movie_id: int,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=20)] = 6,
) -> list[SimilarMovieRead]:
    target = get_movie_or_404(session, movie_id)
    movies = {m.id: m for m in session.exec(select(Movie)).all() if m.id is not None}

    def features(movie: Movie) -> MovieFeatures:
        assert movie.id is not None
        return MovieFeatures(
            id=movie.id,
            genres=frozenset(genre.name for genre in movie.genres),
            director=movie.director,
            overview=movie.overview,
        )

    ranked = rank_similar(features(target), [features(m) for m in movies.values()], limit)
    stats = rating_stats(session, [found for found, _ in ranked])
    return [
        SimilarMovieRead(
            **to_movie_read(movies[found], stats.get(found)).model_dump(), similarity=score
        )
        for found, score in ranked
    ]
