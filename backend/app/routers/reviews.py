"""리뷰 API: 등록(감성분석 자동 실행), 전체 조회, 단건 조회, 삭제."""

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlmodel import col, select

from backend.app.db import SessionDep
from backend.app.deps import DuplicateGuardDep, SentimentDep
from backend.app.models import Movie, Review, ReviewCreate, ReviewRead, SentimentResult
from backend.app.services.sentiment import normalize_text

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/reviews", tags=["reviews"])


def to_review_read(review: Review, movie_title: str | None) -> ReviewRead:
    """테이블 모델 → 응답 모델 변환 (감성 결과를 sentiment 객체로 묶는다)."""
    assert review.id is not None
    return ReviewRead(
        id=review.id,
        movie_id=review.movie_id,
        movie_title=movie_title,
        author_name=review.author_name,
        content=review.content,
        sentiment=SentimentResult(
            label=review.sentiment_label,
            positive_prob=review.positive_prob,
            score=review.sentiment_score,
            model_version=review.model_version,
        ),
        created_at=review.created_at,
    )


@router.post(
    "",
    response_model=ReviewRead,
    status_code=status.HTTP_201_CREATED,
    summary="리뷰 등록 (감성분석 자동 실행)",
    description="영화 ID, 작성자 이름, 리뷰 내용을 받아 저장합니다. "
    "저장 전에 감성분석을 실행하고, 결과(긍정/중립/부정, 확률, 0~10점)를 함께 저장·반환합니다.",
    responses={
        404: {"description": "영화 없음"},
        409: {"description": "같은 리뷰를 짧은 시간 안에 다시 등록함 (연타 방지)"},
        429: {"description": "요청이 너무 많음 (Retry-After 헤더 참고)"},
        503: {"description": "감성분석 모델이 바쁨 (Retry-After 헤더 참고)"},
    },
)
def create_review(
    payload: ReviewCreate,
    session: SessionDep,
    sentiment: SentimentDep,
    duplicates: DuplicateGuardDep,
) -> ReviewRead:
    movie = session.get(Movie, payload.movie_id)
    if movie is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="영화를 찾을 수 없습니다")

    # 같은 영화에 같은 작성자가 같은 내용을 짧은 시간 안에 또 보내면 연타로 보고 거절한다
    claim = (payload.movie_id, payload.author_name, normalize_text(payload.content))
    if duplicates is not None and not duplicates.claim(claim):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="같은 리뷰를 방금 등록했습니다. 잠시 후 다시 시도해 주세요",
        )
    try:
        # def 엔드포인트라 FastAPI가 스레드풀에서 실행 → 추론 중에도 이벤트 루프는 막히지 않음
        result = sentiment.predict(payload.content)
        review = Review(
            movie_id=payload.movie_id,
            author_name=payload.author_name,
            content=payload.content,
            sentiment_label=result.label,
            positive_prob=result.positive_prob,
            sentiment_score=result.score,
            model_version=result.model_version,
        )
        session.add(review)
        session.commit()
        session.refresh(review)
    except Exception:
        if duplicates is not None:
            duplicates.release(claim)  # 실패한 요청은 바로 다시 시도할 수 있게 한다
        raise
    logger.info(
        "리뷰 등록: id=%s movie_id=%s label=%s score=%.1f",
        review.id,
        review.movie_id,
        result.label,
        result.score,
    )
    return to_review_read(review, movie.title)


@router.get(
    "",
    response_model=list[ReviewRead],
    summary="전체 리뷰 조회 (최신순)",
    description="최근 등록된 리뷰부터 돌려줍니다. 기본 10개 (미션: 최근 리뷰 10개 표시).",
)
def list_reviews(
    session: SessionDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> list[ReviewRead]:
    rows = session.exec(
        select(Review, Movie.title)
        .join(Movie)
        .order_by(col(Review.created_at).desc(), col(Review.id).desc())
        .offset(skip)
        .limit(limit)
    ).all()
    return [to_review_read(review, title) for review, title in rows]


@router.get(
    "/{review_id}",
    response_model=ReviewRead,
    summary="특정 리뷰 조회",
    responses={404: {"description": "리뷰 없음"}},
)
def get_review(review_id: int, session: SessionDep) -> ReviewRead:
    review = session.get(Review, review_id)
    if review is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="리뷰를 찾을 수 없습니다")
    return to_review_read(review, review.movie.title if review.movie else None)


@router.delete(
    "/{review_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="특정 리뷰 삭제",
    responses={404: {"description": "리뷰 없음"}},
)
def delete_review(review_id: int, session: SessionDep) -> None:
    review = session.get(Review, review_id)
    if review is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="리뷰를 찾을 수 없습니다")
    session.delete(review)
    session.commit()
    logger.info("리뷰 삭제: id=%s", review_id)
