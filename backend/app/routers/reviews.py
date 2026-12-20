"""리뷰 API: 등록(감성분석 자동 실행), 전체·영화별 조회, 단건 조회, 수정(감성 재분석), 삭제."""

import logging
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import func
from sqlmodel import Session, col, select

from backend.app.db import SessionDep
from backend.app.deps import AdminUserDep, CurrentUserDep, DuplicateGuardDep, SentimentDep
from backend.app.models import (
    Movie,
    Review,
    ReviewComment,
    ReviewCreate,
    ReviewRead,
    ReviewRemoval,
    ReviewUpdate,
    SentimentResult,
)
from backend.app.services.hangul import title_matches
from backend.app.services.sentiment import normalize_text

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/reviews", tags=["reviews"])


REMOVED_NOTICE = "신고로 삭제된 리뷰입니다."
KST_OFFSET = timedelta(hours=9)


def removed_review_ids(session: Session, review_ids: Iterable[int]) -> set[int]:
    """주어진 리뷰 중 관리자가 신고 처리해 가린 리뷰의 id."""
    ids = list(review_ids)
    if not ids:
        return set()
    return set(
        session.exec(
            select(ReviewRemoval.review_id).where(col(ReviewRemoval.review_id).in_(ids))
        ).all()
    )


def to_review_read(
    review: Review, movie_title: str | None, comment_count: int = 0, removed: bool = False
) -> ReviewRead:
    """테이블 모델 → 응답 모델 변환 (감성 결과를 sentiment 객체로 묶는다).

    가려진 리뷰는 내용을 안내 문구로 바꿔서 내보낸다 (원문이 응답에 나가지 않는다).
    """
    assert review.id is not None
    return ReviewRead(
        id=review.id,
        comment_count=comment_count,
        movie_id=review.movie_id,
        movie_title=movie_title,
        author_name=review.author_name,
        content=REMOVED_NOTICE if removed else review.content,
        sentiment=SentimentResult(
            label=review.sentiment_label,
            positive_prob=review.positive_prob,
            score=review.sentiment_score,
            model_version=review.model_version,
        ),
        created_at=review.created_at,
        removed=removed,
    )


def kst_day_range(day: date) -> tuple[datetime, datetime]:
    """한국 시간 기준 하루를 DB에 저장된 UTC 시각 범위 [시작, 끝)로 바꾼다."""
    start = datetime.combine(day, time.min) - KST_OFFSET
    return start.replace(tzinfo=UTC), (start + timedelta(days=1)).replace(tzinfo=UTC)


@router.post(
    "",
    response_model=ReviewRead,
    status_code=status.HTTP_201_CREATED,
    summary="리뷰 등록 (감성분석 자동 실행)",
    description="영화 ID와 리뷰 내용을 받아 저장합니다. "
    "로그인이 필요하고 작성자는 내 닉네임입니다. "
    "저장 전에 감성분석을 실행하고, 결과(긍정/중립/부정, 확률, 0~10점)를 함께 저장·반환합니다.",
    responses={
        401: {"description": "로그인 필요"},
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
    user: CurrentUserDep,
) -> ReviewRead:
    movie = session.get(Movie, payload.movie_id)
    if movie is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="영화를 찾을 수 없습니다")

    # 같은 영화에 같은 작성자가 같은 내용을 짧은 시간 안에 또 보내면 연타로 보고 거절한다
    claim = (payload.movie_id, user.nickname, normalize_text(payload.content))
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
            author_name=user.nickname,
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


def comment_count_subquery() -> Any:
    """리뷰별 (삭제되지 않은) 댓글 수. 리뷰 목록에 붙이거나 '댓글순' 정렬에 쓴다."""
    return (
        select(ReviewComment.review_id, func.count().label("comment_count"))
        .where(col(ReviewComment.is_deleted).is_(False))
        .group_by(col(ReviewComment.review_id))
        .subquery()
    )


def count_comments(session: Session, review_id: int) -> int:
    return session.exec(
        select(func.count())
        .select_from(ReviewComment)
        .where(ReviewComment.review_id == review_id, col(ReviewComment.is_deleted).is_(False))
    ).one()


@router.get(
    "",
    response_model=list[ReviewRead],
    summary="리뷰 조회 (최신순·댓글순, 영화별·날짜별, 페이지)",
    description="기본은 최근 등록된 리뷰부터 10개입니다 (미션: 최근 리뷰 10개 표시). "
    "movie_id로 한 영화의 리뷰만, q로 제목(초성 가능)이 맞는 영화들의 리뷰만, "
    "day로 그날(한국 시간) 쓴 리뷰만, "
    "sort=comments로 댓글 많은 순으로 볼 수 있고 skip·limit으로 페이지를 넘깁니다. "
    "조건에 맞는 전체 개수는 X-Total-Count 헤더에 담깁니다. "
    "관리자가 신고 처리한 리뷰는 removed가 true이고 내용이 안내 문구로 바뀌어 나옵니다.",
)
def list_reviews(
    session: SessionDep,
    response: Response,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    movie_id: Annotated[int | None, Query(description="이 영화의 리뷰만")] = None,
    day: Annotated[date | None, Query(description="이 날짜(한국 시간)에 쓴 리뷰만")] = None,
    q: Annotated[
        str | None,
        Query(max_length=50, description="영화 제목 검색어 (초성 가능, 예: ㄱㅅㅊ)"),
    ] = None,
    sort: Annotated[
        Literal["latest", "comments"], Query(description="latest=최신순, comments=댓글 많은 순")
    ] = "latest",
) -> list[ReviewRead]:
    counts = comment_count_subquery()
    comment_count = func.coalesce(counts.c.comment_count, 0)
    statement = (
        select(Review, Movie.title, comment_count)
        .join(Movie)
        .outerjoin(counts, counts.c.review_id == Review.id)
    )
    total_statement = select(func.count()).select_from(Review)
    if movie_id is not None:
        statement = statement.where(Review.movie_id == movie_id)
        total_statement = total_statement.where(Review.movie_id == movie_id)
    if q is not None and q.strip():
        matching = [
            movie_id
            for movie_id, title in session.exec(select(Movie.id, Movie.title)).all()
            if movie_id is not None and title_matches(q, title)
        ]
        in_movies = col(Review.movie_id).in_(matching)
        statement = statement.where(in_movies)
        total_statement = total_statement.where(in_movies)
    if day is not None:
        day_start, day_end = kst_day_range(day)
        in_day = (col(Review.created_at) >= day_start) & (col(Review.created_at) < day_end)
        statement = statement.where(in_day)
        total_statement = total_statement.where(in_day)
    order: list[Any] = [col(Review.created_at).desc(), col(Review.id).desc()]
    if sort == "comments":
        order.insert(0, comment_count.desc())
    rows = session.exec(statement.order_by(*order).offset(skip).limit(limit)).all()
    response.headers["X-Total-Count"] = str(session.exec(total_statement).one())
    removed = removed_review_ids(session, (review.id for review, _, _ in rows if review.id))
    return [
        to_review_read(review, title, count, review.id in removed) for review, title, count in rows
    ]


@router.get(
    "/mine",
    response_model=list[ReviewRead],
    summary="내가 쓴 리뷰 모아보기",
    description="로그인한 사용자가 쓴 리뷰를 최신순으로 돌려줍니다. "
    "skip·limit으로 페이지를 넘기고, 전체 개수는 X-Total-Count 헤더에 담깁니다. "
    "관리자가 신고 처리한 리뷰는 removed가 true이고 내용이 안내 문구로 바뀌어 나옵니다.",
    responses={401: {"description": "로그인 필요"}},
)
def list_my_reviews(
    session: SessionDep,
    response: Response,
    user: CurrentUserDep,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> list[ReviewRead]:
    counts = comment_count_subquery()
    comment_count = func.coalesce(counts.c.comment_count, 0)
    rows = session.exec(
        select(Review, Movie.title, comment_count)
        .join(Movie)
        .outerjoin(counts, counts.c.review_id == Review.id)
        .where(Review.author_name == user.nickname)
        .order_by(col(Review.created_at).desc(), col(Review.id).desc())
        .offset(skip)
        .limit(limit)
    ).all()
    total = session.exec(
        select(func.count()).select_from(Review).where(Review.author_name == user.nickname)
    ).one()
    response.headers["X-Total-Count"] = str(total)
    removed = removed_review_ids(session, (review.id for review, _, _ in rows if review.id))
    return [
        to_review_read(review, title, count, review.id in removed) for review, title, count in rows
    ]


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
    return to_review_read(
        review,
        review.movie.title if review.movie else None,
        count_comments(session, review_id),
        review_id in removed_review_ids(session, [review_id]),
    )


@router.post(
    "/{review_id}/remove",
    response_model=ReviewRead,
    summary="리뷰 신고 처리 (관리자)",
    description='관리자가 리뷰를 신고 처리해 가립니다. 리뷰는 "신고로 삭제된 리뷰입니다"로 '
    "보이고 영화 평점 계산에서도 빠집니다. 이미 처리된 리뷰에 다시 요청해도 같은 결과입니다.",
    responses={
        401: {"description": "로그인 필요"},
        403: {"description": "관리자 권한 필요"},
        404: {"description": "리뷰 없음"},
    },
)
def remove_review(review_id: int, session: SessionDep, admin: AdminUserDep) -> ReviewRead:
    review = session.get(Review, review_id)
    if review is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="리뷰를 찾을 수 없습니다")
    if session.get(ReviewRemoval, review_id) is None:
        session.add(ReviewRemoval(review_id=review_id, removed_by=admin.nickname))
        session.commit()
        logger.info("리뷰 신고 처리: id=%s by=%s", review_id, admin.nickname)
    return to_review_read(
        review,
        review.movie.title if review.movie else None,
        count_comments(session, review_id),
        removed=True,
    )


@router.patch(
    "/{review_id}",
    response_model=ReviewRead,
    summary="내 리뷰 수정 (감성분석 다시 실행)",
    description="내가 쓴 리뷰의 내용을 바꿉니다. 바뀐 내용으로 감성분석을 다시 실행해 "
    "감성 결과와 점수도 함께 갱신하므로 영화 평점도 그에 맞게 바뀝니다.",
    responses={
        401: {"description": "로그인 필요"},
        403: {"description": "다른 사람이 쓴 리뷰"},
        404: {"description": "리뷰 없음"},
        409: {"description": "신고로 삭제된 리뷰는 수정할 수 없음"},
        503: {"description": "감성분석 모델이 바쁨 (Retry-After 헤더 참고)"},
    },
)
def update_review(
    review_id: int,
    payload: ReviewUpdate,
    session: SessionDep,
    sentiment: SentimentDep,
    user: CurrentUserDep,
) -> ReviewRead:
    review = session.get(Review, review_id)
    if review is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="리뷰를 찾을 수 없습니다")
    if review.author_name != user.nickname:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="내가 쓴 리뷰만 수정할 수 있습니다"
        )
    if session.get(ReviewRemoval, review_id) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="신고로 삭제된 리뷰는 수정할 수 없습니다"
        )
    result = sentiment.predict(payload.content)
    review.content = payload.content
    review.sentiment_label = result.label
    review.positive_prob = result.positive_prob
    review.sentiment_score = result.score
    review.model_version = result.model_version
    session.add(review)
    session.commit()
    session.refresh(review)
    logger.info("리뷰 수정: id=%s label=%s score=%.1f", review_id, result.label, result.score)
    return to_review_read(
        review, review.movie.title if review.movie else None, count_comments(session, review_id)
    )


@router.delete(
    "/{review_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="특정 리뷰 삭제",
    responses={
        401: {"description": "로그인 필요"},
        403: {"description": "다른 사람이 쓴 리뷰"},
        404: {"description": "리뷰 없음"},
    },
)
def delete_review(review_id: int, session: SessionDep, user: CurrentUserDep) -> None:
    review = session.get(Review, review_id)
    if review is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="리뷰를 찾을 수 없습니다")
    if review.author_name != user.nickname:  # 닉네임은 가입 시 중복이 막혀 있어 작성자 구분에 쓴다
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="내가 쓴 리뷰만 삭제할 수 있습니다"
        )
    session.delete(review)
    session.commit()
    logger.info("리뷰 삭제: id=%s", review_id)
