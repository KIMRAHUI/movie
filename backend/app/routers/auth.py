"""회원가입·로그인 API. 닉네임과 비밀번호만 쓰는 가벼운 방식이다."""

import logging
from datetime import timedelta

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from backend.app.config import get_settings
from backend.app.db import SessionDep
from backend.app.deps import CurrentUserDep
from backend.app.models import LoginRequest, SignupRequest, TokenRead, User, UserRead
from backend.app.services.auth import (
    DUMMY_HASH,
    create_access_token,
    hash_password,
    verify_password,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


def to_user_read(user: User) -> UserRead:
    assert user.id is not None
    is_admin = user.nickname in get_settings().admin_nicknames
    return UserRead(id=user.id, nickname=user.nickname, is_admin=is_admin)


def to_token(user: User) -> TokenRead:
    assert user.id is not None
    settings = get_settings()
    token = create_access_token(
        user.id, settings.secret_key, timedelta(hours=settings.token_expire_hours)
    )
    return TokenRead(access_token=token, user=to_user_read(user))


@router.post(
    "/signup",
    response_model=TokenRead,
    status_code=status.HTTP_201_CREATED,
    summary="회원가입",
    description="닉네임과 비밀번호로 가입합니다. 비밀번호는 해시로만 저장되고, "
    "가입하면 바로 로그인된 상태의 토큰을 돌려줍니다.",
    responses={409: {"description": "이미 사용 중이거나 사용할 수 없는 닉네임"}},
)
def signup(payload: SignupRequest, session: SessionDep) -> TokenRead:
    if payload.nickname in get_settings().admin_nicknames:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="사용할 수 없는 닉네임입니다")
    taken = session.exec(select(User.id).where(User.nickname == payload.nickname)).first()
    if taken is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="이미 사용 중인 닉네임입니다")
    user = User(nickname=payload.nickname, password_hash=hash_password(payload.password))
    session.add(user)
    try:
        session.commit()
    except IntegrityError:  # 동시에 같은 닉네임으로 가입한 경우
        session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="이미 사용 중인 닉네임입니다"
        ) from None
    session.refresh(user)
    logger.info("회원가입: id=%s", user.id)
    return to_token(user)


@router.post(
    "/login",
    response_model=TokenRead,
    summary="로그인",
    description="닉네임과 비밀번호가 맞으면 토큰(JWT)을 돌려줍니다. 이후 요청의 "
    "`Authorization: Bearer <토큰>` 헤더로 보냅니다. 토큰은 설정된 시간이 지나면 만료됩니다.",
    responses={401: {"description": "닉네임 또는 비밀번호가 틀림"}},
)
def login(payload: LoginRequest, session: SessionDep) -> TokenRead:
    user = session.exec(select(User).where(User.nickname == payload.nickname)).first()
    # 없는 닉네임이어도 해시 계산을 한 번 해서, 응답 시간으로 가입 여부를 알 수 없게 한다
    stored = user.password_hash if user else DUMMY_HASH
    if not verify_password(payload.password, stored) or user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="닉네임 또는 비밀번호가 올바르지 않습니다",
            headers={"WWW-Authenticate": "Bearer"},
        )
    logger.info("로그인: id=%s", user.id)
    return to_token(user)


@router.get(
    "/me",
    response_model=UserRead,
    summary="내 정보",
    description="토큰이 유효한지 확인하고 로그인한 사용자를 돌려줍니다.",
    responses={401: {"description": "로그인하지 않았거나 토큰이 만료됨"}},
)
def me(user: CurrentUserDep) -> UserRead:
    return to_user_read(user)
