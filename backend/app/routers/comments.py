"""리뷰 댓글 API: 댓글·대댓글(한 단계) 등록, 리뷰별 조회, 수정, 삭제.

내가 쓴 댓글만 고치거나 지울 수 있다. '내가 썼는지'는 요청의 X-Client-Id와 댓글을 쓸 때 저장해 둔
값이 같은지로 판단한다 (로그인은 없는 가벼운 방식이라, 사용자 인증이 아니라 실수 방지용 수준이다).
"""

import logging

from fastapi import APIRouter, HTTPException, status
from sqlmodel import Session, col, select

from backend.app.db import SessionDep
from backend.app.deps import ClientIdDep, OwnerDep
from backend.app.models import (
    CommentCreate,
    CommentRead,
    CommentUpdate,
    Review,
    ReviewComment,
    utcnow,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["comments"])

DELETED_TEXT = "삭제된 댓글입니다"


def to_comment_read(
    comment: ReviewComment, viewer: str | None, replies: list[CommentRead] | None = None
) -> CommentRead:
    assert comment.id is not None
    return CommentRead(
        id=comment.id,
        review_id=comment.review_id,
        parent_id=comment.parent_id,
        author_name="" if comment.is_deleted else comment.author_name,
        content=DELETED_TEXT if comment.is_deleted else comment.content,
        is_deleted=comment.is_deleted,
        is_mine=viewer is not None and not comment.is_deleted and comment.owner_id == viewer,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
        replies=replies or [],
    )


def get_comment_or_404(session: Session, comment_id: int) -> ReviewComment:
    comment = session.get(ReviewComment, comment_id)
    if comment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="댓글을 찾을 수 없습니다")
    return comment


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
    "대댓글에는 다시 대댓글을 달 수 없습니다(깊이 한 단계). X-Client-Id 헤더가 필요합니다.",
    responses={
        400: {"description": "X-Client-Id 헤더 없음"},
        404: {"description": "리뷰 또는 부모 댓글 없음"},
        422: {"description": "대댓글에 대댓글을 달았거나 다른 리뷰의 댓글을 부모로 지정함"},
    },
)
def create_comment(
    review_id: int, payload: CommentCreate, session: SessionDep, owner: OwnerDep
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
        author_name=payload.author_name,
        owner_id=owner,
        content=payload.content,
    )
    session.add(comment)
    session.commit()
    session.refresh(comment)
    logger.info(
        "댓글 등록: id=%s review_id=%s parent_id=%s", comment.id, review_id, comment.parent_id
    )
    return to_comment_read(comment, owner)


@router.get(
    "/reviews/{review_id}/comments",
    response_model=list[CommentRead],
    summary="리뷰별 댓글 조회",
    description="댓글을 작성순으로, 각 댓글 아래에 대댓글을 묶어서 돌려줍니다. "
    "X-Client-Id를 보내면 내가 쓴 댓글에 is_mine=true가 붙습니다.",
    responses={404: {"description": "리뷰 없음"}},
)
def list_comments(review_id: int, session: SessionDep, viewer: ClientIdDep) -> list[CommentRead]:
    if session.get(Review, review_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="리뷰를 찾을 수 없습니다")
    rows = session.exec(
        select(ReviewComment)
        .where(ReviewComment.review_id == review_id)
        .order_by(col(ReviewComment.created_at), col(ReviewComment.id))
    ).all()
    replies: dict[int, list[CommentRead]] = {}
    for row in rows:
        if row.parent_id is not None:
            replies.setdefault(row.parent_id, []).append(to_comment_read(row, viewer))
    return [
        to_comment_read(row, viewer, replies.get(row.id or 0))
        for row in rows
        if row.parent_id is None
    ]


@router.patch(
    "/comments/{comment_id}",
    response_model=CommentRead,
    summary="댓글 수정 (내가 쓴 댓글만)",
    responses={
        403: {"description": "다른 사람이 쓴 댓글"},
        404: {"description": "댓글 없음 (삭제된 댓글 포함)"},
    },
)
def update_comment(
    comment_id: int, payload: CommentUpdate, session: SessionDep, owner: OwnerDep
) -> CommentRead:
    comment = get_comment_or_404(session, comment_id)
    if comment.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="삭제된 댓글입니다")
    require_owner(comment, owner, "수정")
    comment.content = payload.content
    comment.updated_at = utcnow()
    session.add(comment)
    session.commit()
    session.refresh(comment)
    logger.info("댓글 수정: id=%s", comment_id)
    return to_comment_read(comment, owner)


@router.delete(
    "/comments/{comment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="댓글 삭제 (내가 쓴 댓글만)",
    description="대댓글이 없으면 완전히 지우고, 대댓글이 달린 댓글은 "
    "'삭제된 댓글입니다'로 남깁니다. "
    "대댓글을 지웠는데 부모가 이미 삭제 표시였고 다른 대댓글이 없으면 부모도 함께 지웁니다.",
    responses={
        403: {"description": "다른 사람이 쓴 댓글"},
        404: {"description": "댓글 없음"},
    },
)
def delete_comment(comment_id: int, session: SessionDep, owner: OwnerDep) -> None:
    comment = get_comment_or_404(session, comment_id)
    if comment.is_deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="이미 삭제된 댓글입니다")
    require_owner(comment, owner, "삭제")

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
