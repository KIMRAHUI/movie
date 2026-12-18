"""리뷰 댓글 API: 댓글·대댓글(한 단계) 등록, 리뷰별 조회, 수정, 삭제, 신고.

쓰기는 모두 로그인이 필요하고, 내가 쓴 댓글만 고치거나 지울 수 있다. 댓글에 신고가 3번 쌓이면
'신고로 삭제된 댓글입니다'로 바뀌고, 그 아래 대댓글은 그대로 남는다.
"""

import logging

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from backend.app.db import SessionDep
from backend.app.deps import CurrentUserDep, OptionalUserDep
from backend.app.models import (
    CommentCreate,
    CommentRead,
    CommentReport,
    CommentUpdate,
    ReportResult,
    Review,
    ReviewComment,
    utcnow,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["comments"])

DELETED_TEXT = "삭제된 댓글입니다"
REPORTED_TEXT = "신고로 삭제된 댓글입니다"
REPORT_LIMIT = 3  # 이 수만큼 신고가 쌓이면 삭제 처리한다


def to_comment_read(
    comment: ReviewComment,
    viewer: str | None,
    replies: list[CommentRead] | None = None,
    report_count: int = 0,
    reported_by_me: bool = False,
) -> CommentRead:
    assert comment.id is not None
    removed = comment.is_deleted and report_count >= REPORT_LIMIT
    return CommentRead(
        id=comment.id,
        review_id=comment.review_id,
        parent_id=comment.parent_id,
        author_name="" if comment.is_deleted else comment.author_name,
        content=(REPORTED_TEXT if removed else DELETED_TEXT)
        if comment.is_deleted
        else comment.content,
        is_deleted=comment.is_deleted,
        is_mine=viewer is not None and not comment.is_deleted and comment.owner_id == viewer,
        removed_by_report=removed,
        reported_by_me=reported_by_me,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
        replies=replies or [],
    )


def get_comment_or_404(session: Session, comment_id: int) -> ReviewComment:
    comment = session.get(ReviewComment, comment_id)
    if comment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="댓글을 찾을 수 없습니다")
    return comment


def report_counts(session: Session, comment_ids: list[int]) -> dict[int, int]:
    """댓글별 받은 신고 수. 신고가 없는 댓글은 들어 있지 않다."""
    if not comment_ids:
        return {}
    rows = session.exec(
        select(CommentReport.comment_id, func.count())
        .where(col(CommentReport.comment_id).in_(comment_ids))
        .group_by(col(CommentReport.comment_id))
    ).all()
    return dict(rows)


def reported_ids(session: Session, reporter_id: int | None, comment_ids: list[int]) -> set[int]:
    """이 사용자가 이미 신고한 댓글 id들."""
    if reporter_id is None or not comment_ids:
        return set()
    rows = session.exec(
        select(CommentReport.comment_id).where(
            CommentReport.reporter_id == reporter_id,
            col(CommentReport.comment_id).in_(comment_ids),
        )
    ).all()
    return set(rows)


def require_owner(comment: ReviewComment, owner: str, action: str) -> None:
    """남이 쓴 댓글은 고치거나 지울 수 없다."""
    if comment.owner_id != owner:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail=f"내가 쓴 댓글만 {action}할 수 있습니다"
        )


@router.post(
    "/reviews/{review_id}/comments",
    response_model=CommentRead,
    status_code=status.HTTP_201_CREATED,
    summary="댓글·대댓글 등록",
    description="리뷰에 댓글을 답니다. parent_id를 주면 그 댓글에 대한 대댓글이 됩니다. "
    "대댓글에는 다시 대댓글을 달 수 없습니다(깊이 한 단계). 로그인이 필요하고 "
    "작성자는 내 닉네임입니다.",
    responses={
        401: {"description": "로그인 필요"},
        404: {"description": "리뷰 또는 부모 댓글 없음"},
        422: {"description": "대댓글에 대댓글을 달았거나 다른 리뷰의 댓글을 부모로 지정함"},
    },
)
def create_comment(
    review_id: int, payload: CommentCreate, session: SessionDep, user: CurrentUserDep
) -> CommentRead:
    if session.get(Review, review_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="리뷰를 찾을 수 없습니다")
    if payload.parent_id is not None:
        parent = get_comment_or_404(session, payload.parent_id)
        if parent.review_id != review_id:
            raise HTTPException(
                422,
                detail="다른 리뷰의 댓글에는 답글을 달 수 없습니다",
            )
        if parent.parent_id is not None:
            raise HTTPException(
                422,
                detail="답글에는 다시 답글을 달 수 없습니다",
            )
        if parent.is_deleted:
            raise HTTPException(422, detail="삭제된 댓글에는 답글을 달 수 없습니다")
    comment = ReviewComment(
        review_id=review_id,
        parent_id=payload.parent_id,
        author_name=user.nickname,
        owner_id=str(user.id),
        content=payload.content,
    )
    session.add(comment)
    session.commit()
    session.refresh(comment)
    logger.info(
        "댓글 등록: id=%s review_id=%s parent_id=%s", comment.id, review_id, comment.parent_id
    )
    return to_comment_read(comment, str(user.id))


@router.get(
    "/reviews/{review_id}/comments",
    response_model=list[CommentRead],
    summary="리뷰별 댓글 조회",
    description="댓글을 작성순으로, 각 댓글 아래에 대댓글을 묶어서 돌려줍니다. "
    "로그인한 상태면 내가 쓴 댓글에 is_mine=true, "
    "내가 신고한 댓글에 reported_by_me=true가 붙습니다.",
    responses={404: {"description": "리뷰 없음"}},
)
def list_comments(review_id: int, session: SessionDep, user: OptionalUserDep) -> list[CommentRead]:
    if session.get(Review, review_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="리뷰를 찾을 수 없습니다")
    rows = session.exec(
        select(ReviewComment)
        .where(ReviewComment.review_id == review_id)
        .order_by(col(ReviewComment.created_at), col(ReviewComment.id))
    ).all()
    viewer = str(user.id) if user else None
    counts = report_counts(session, [row.id for row in rows if row.id is not None])
    mine = reported_ids(session, user.id if user else None, [row.id or 0 for row in rows])

    def read(row: ReviewComment, replies: list[CommentRead] | None = None) -> CommentRead:
        comment_id = row.id or 0
        return to_comment_read(row, viewer, replies, counts.get(comment_id, 0), comment_id in mine)

    replies: dict[int, list[CommentRead]] = {}
    for row in rows:
        if row.parent_id is not None:
            replies.setdefault(row.parent_id, []).append(read(row))
    return [read(row, replies.get(row.id or 0)) for row in rows if row.parent_id is None]


@router.patch(
    "/comments/{comment_id}",
    response_model=CommentRead,
    summary="댓글 수정 (내가 쓴 댓글만)",
    responses={
        401: {"description": "로그인 필요"},
        403: {"description": "다른 사람이 쓴 댓글"},
        404: {"description": "댓글 없음 (삭제된 댓글 포함)"},
    },
)
def update_comment(
    comment_id: int, payload: CommentUpdate, session: SessionDep, user: CurrentUserDep
) -> CommentRead:
    comment = get_comment_or_404(session, comment_id)
    if comment.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="삭제된 댓글입니다")
    require_owner(comment, str(user.id), "수정")
    comment.content = payload.content
    comment.updated_at = utcnow()
    session.add(comment)
    session.commit()
    session.refresh(comment)
    logger.info("댓글 수정: id=%s", comment_id)
    return to_comment_read(comment, str(user.id))


@router.delete(
    "/comments/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="댓글 삭제 (내가 쓴 댓글만)",
    description="대댓글이 없으면 완전히 지우고, 대댓글이 달린 댓글은 "
    "'삭제된 댓글입니다'로 남깁니다. "
    "대댓글을 지웠는데 부모가 이미 삭제 표시였고 다른 대댓글이 없으면 부모도 함께 지웁니다.",
    responses={
        401: {"description": "로그인 필요"},
        403: {"description": "다른 사람이 쓴 댓글"},
        404: {"description": "댓글 없음"},
    },
)
def delete_comment(comment_id: int, session: SessionDep, user: CurrentUserDep) -> None:
    comment = get_comment_or_404(session, comment_id)
    if comment.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="이미 삭제된 댓글입니다")
    require_owner(comment, str(user.id), "삭제")

    has_replies = (
        session.exec(select(ReviewComment.id).where(ReviewComment.parent_id == comment_id)).first()
        is not None
    )
    if has_replies:
        comment.is_deleted = True
        session.add(comment)
    else:
        parent = session.get(ReviewComment, comment.parent_id) if comment.parent_id else None
        session.delete(comment)
        session.flush()
        if parent is not None and parent.is_deleted:
            siblings = session.exec(
                select(ReviewComment.id).where(ReviewComment.parent_id == parent.id)
            ).first()
            if siblings is None:  # 남은 답글이 없는 '삭제된 댓글'은 껍데기만 남으니 같이 지운다
                session.delete(parent)
    session.commit()
    logger.info("댓글 삭제: id=%s soft=%s", comment_id, has_replies)


@router.post(
    "/comments/{comment_id}/report",
    response_model=ReportResult,
    summary="댓글 신고",
    description=f"댓글을 신고합니다. 한 사용자가 한 댓글을 한 번만, 내 댓글은 신고할 수 없습니다. "
    f"신고가 {REPORT_LIMIT}번 쌓이면 댓글이 '{REPORTED_TEXT}'로 바뀌고 대댓글은 그대로 남습니다.",
    responses={
        401: {"description": "로그인 필요"},
        403: {"description": "내가 쓴 댓글은 신고할 수 없음"},
        404: {"description": "댓글 없음 (삭제된 댓글 포함)"},
        409: {"description": "이미 신고한 댓글"},
    },
)
def report_comment(comment_id: int, session: SessionDep, user: CurrentUserDep) -> ReportResult:
    assert user.id is not None
    comment = get_comment_or_404(session, comment_id)
    if comment.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="삭제된 댓글입니다")
    if comment.owner_id == str(user.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="내가 쓴 댓글은 신고할 수 없습니다")
    session.add(CommentReport(comment_id=comment_id, reporter_id=user.id))
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="이미 신고한 댓글입니다") from None
    count = report_counts(session, [comment_id]).get(comment_id, 0)
    removed = count >= REPORT_LIMIT
    if removed:
        comment.is_deleted = True  # 내용은 응답에서 가리고, 대댓글은 그대로 둔다
        session.add(comment)
    session.commit()
    logger.info("댓글 신고: id=%s count=%d removed=%s", comment_id, count, removed)
    return ReportResult(report_count=count, removed=removed)
