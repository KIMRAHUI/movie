"""SQLModel 테이블 모델과 요청·응답 모델."""

import re
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import field_validator
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel

NICKNAME_PATTERN = re.compile(r"[0-9A-Za-z가-힣_]{2,20}")


def utcnow() -> datetime:
    return datetime.now(UTC)


# 테이블
class MovieGenreLink(SQLModel, table=True):
    """영화-장르 다대다 연결 테이블."""

    __tablename__ = "movie_genres"

    movie_id: int | None = Field(
        default=None, foreign_key="movies.id", primary_key=True, ondelete="CASCADE"
    )
    genre_id: int | None = Field(
        default=None, foreign_key="genres.id", primary_key=True, ondelete="CASCADE"
    )


class Genre(SQLModel, table=True):
    __tablename__ = "genres"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True, max_length=30)

    movies: list["Movie"] = Relationship(back_populates="genres", link_model=MovieGenreLink)


class MovieBase(SQLModel):
    title: str = Field(min_length=1, max_length=200, index=True)
    release_date: date | None = None
    director: str | None = Field(default=None, max_length=100)
    poster_url: str | None = Field(default=None, max_length=500)
    overview: str | None = None


class Movie(MovieBase, table=True):
    __tablename__ = "movies"

    id: int | None = Field(default=None, primary_key=True)
    tmdb_id: int | None = Field(default=None, unique=True, index=True)
    created_at: datetime = Field(default_factory=utcnow)

    genres: list[Genre] = Relationship(back_populates="movies", link_model=MovieGenreLink)
    reviews: list["Review"] = Relationship(back_populates="movie", cascade_delete=True)


class SentimentLabel(StrEnum):
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"


class ReviewBase(SQLModel):
    movie_id: int = Field(foreign_key="movies.id", index=True, ondelete="CASCADE")
    author_name: str = Field(min_length=1, max_length=50)
    content: str = Field(min_length=5, max_length=1000)


class Review(ReviewBase, table=True):
    __tablename__ = "reviews"

    id: int | None = Field(default=None, primary_key=True)
    sentiment_label: SentimentLabel
    positive_prob: float = Field(ge=0, le=1)
    sentiment_score: float = Field(ge=0, le=10)
    model_version: str = Field(max_length=60)
    created_at: datetime = Field(default_factory=utcnow, index=True)

    movie: Movie | None = Relationship(back_populates="reviews")
    comments: list["ReviewComment"] = Relationship(
        back_populates="review",
        cascade_delete=True,
        passive_deletes=True,  # 대댓글은 DB의 ON DELETE CASCADE가 함께 지운다
    )


class ReviewRemoval(SQLModel, table=True):
    """관리자가 신고 처리해 가린 리뷰. reviews 테이블을 바꾸지 않으려고 따로 둔다.

    행이 있으면 리뷰는 "신고로 삭제된 리뷰입니다"로 보이고 평점 계산에서도 빠진다.
    """

    __tablename__ = "review_removals"

    review_id: int = Field(foreign_key="reviews.id", primary_key=True, ondelete="CASCADE")
    removed_by: str = Field(max_length=50, description="신고 처리한 관리자 닉네임")
    created_at: datetime = Field(default_factory=utcnow)


class ReviewComment(SQLModel, table=True):
    """리뷰 댓글. parent_id가 비어 있으면 댓글, 있으면 그 댓글에 단 대댓글(깊이는 한 단계)."""

    __tablename__ = "review_comments"

    id: int | None = Field(default=None, primary_key=True)
    review_id: int = Field(foreign_key="reviews.id", index=True, ondelete="CASCADE")
    parent_id: int | None = Field(
        default=None, foreign_key="review_comments.id", index=True, ondelete="CASCADE"
    )
    author_name: str = Field(min_length=1, max_length=50)
    owner_id: str = Field(
        max_length=64, index=True
    )  # 작성한 사용자의 id(users.id 문자열). 응답에 내보내지 않는다
    content: str = Field(min_length=1, max_length=500)
    is_deleted: bool = Field(
        default=False
    )  # 대댓글이 달린 댓글은 지우지 않고 '삭제된 댓글'로 남긴다
    created_at: datetime = Field(default_factory=utcnow, index=True)
    updated_at: datetime | None = None

    review: Review | None = Relationship(back_populates="comments")


class User(SQLModel, table=True):
    """가입한 사용자. 비밀번호는 해시로만 저장한다."""

    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    nickname: str = Field(max_length=20, unique=True, index=True)
    password_hash: str = Field(max_length=200)
    created_at: datetime = Field(default_factory=utcnow)


class CommentReport(SQLModel, table=True):
    """댓글 신고. 한 사용자는 같은 댓글을 한 번만 신고할 수 있다."""

    __tablename__ = "comment_reports"
    __table_args__ = (UniqueConstraint("comment_id", "reporter_id"),)

    id: int | None = Field(default=None, primary_key=True)
    comment_id: int = Field(foreign_key="review_comments.id", index=True, ondelete="CASCADE")
    reporter_id: int = Field(foreign_key="users.id", index=True, ondelete="CASCADE")
    created_at: datetime = Field(default_factory=utcnow)


class WatchlistItem(SQLModel, table=True):
    """보고싶은 영화 담기. 한 사용자는 같은 영화를 한 번만 담을 수 있다."""

    __tablename__ = "watchlist"
    __table_args__ = (UniqueConstraint("user_id", "movie_id"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True, ondelete="CASCADE")
    movie_id: int = Field(foreign_key="movies.id", index=True, ondelete="CASCADE")
    created_at: datetime = Field(default_factory=utcnow, index=True)


# 요청·응답
class MovieCreate(MovieBase):
    """영화 등록 요청. 미션 필수 입력: 제목, 개봉일, 감독, 장르, 포스터 URL."""

    genres: list[str] = Field(default_factory=list, max_length=10)
    tmdb_id: int | None = None

    # SQLModel은 model_config를 dict(SQLModelConfig)로 받는다
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "title": "기생충",
                    "release_date": "2019-05-30",
                    "director": "봉준호",
                    "genres": ["드라마", "스릴러"],
                    "poster_url": "https://image.tmdb.org/t/p/w500/example.jpg",
                }
            ]
        }
    }

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("제목은 비워 둘 수 없습니다")
        return value

    @field_validator("poster_url")
    @classmethod
    def _check_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not value.startswith(("http://", "https://")):
            raise ValueError("poster_url은 http:// 또는 https:// 로 시작해야 합니다")
        return value

    @field_validator("genres")
    @classmethod
    def _clean_genres(cls, values: list[str]) -> list[str]:
        """앞뒤 공백 제거, 빈 값·중복 제거 (입력 순서는 유지)."""
        cleaned: list[str] = []
        for name in (v.strip() for v in values):
            if name and name not in cleaned:
                cleaned.append(name)
        return cleaned


class MovieRead(MovieBase):
    id: int
    tmdb_id: int | None
    genres: list[str]
    rating: float | None = Field(description="리뷰 감성 점수 평균 (0~10). 리뷰가 없으면 null")
    review_count: int
    created_at: datetime


class SimilarMovieRead(MovieRead):
    similarity: float = Field(description="비슷한 정도 (0~1). 장르·줄거리·감독을 합쳐 계산")


class BulkImportRequest(SQLModel):
    """TMDB에서 영화를 여러 편 가져오는 요청."""

    category: Literal["popular", "top_rated", "now_playing"] = Field(
        default="popular", description="인기 / 평점 높은 순 / 현재 상영작 (genres가 있으면 무시)"
    )
    genres: list[str] = Field(
        default_factory=list,
        max_length=5,
        description="장르 이름(예: 액션). 주면 장르마다 인기 영화를 가져온다",
    )
    count: int = Field(
        default=10, ge=1, le=20, description="그룹(카테고리 또는 장르)마다 새로 등록할 편수"
    )


class BulkImportResult(SQLModel):
    imported: list[MovieRead]
    skipped: int = Field(description="이미 등록됐거나 포스터가 없어 건너뛴 영화 수")
    failed: int = Field(description="상세 정보를 못 받아 실패한 영화 수")


class TrailerRead(SQLModel):
    url: str | None = Field(description="예고편 유튜브 주소. 없으면 null")


class GenreRead(SQLModel):
    name: str
    movie_count: int = Field(description="이 장르에 속한 영화 수")


class SentimentResult(SQLModel):
    label: SentimentLabel
    positive_prob: float = Field(description="긍정 확률 (0~1)")
    score: float = Field(description="감성 점수 0~10 = (긍정 확률 + 중립 확률 × 0.5) × 10")
    model_version: str


class ReviewCreate(SQLModel):
    """리뷰 등록 요청. 영화 선택(movie_id)과 리뷰 내용을 받는다. 작성자는 로그인한 닉네임이다."""

    movie_id: int
    content: str = Field(min_length=5, max_length=1000)

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "movie_id": 1,
                    "content": "배우들 연기가 미쳤고 마지막 20분은 소름이었어요",
                }
            ]
        }
    }

    @field_validator("content")
    @classmethod
    def _normalize_spaces(cls, value: str) -> str:
        """연속 공백·줄바꿈을 공백 하나로 정리한다."""
        return " ".join(value.split())


class ReviewUpdate(SQLModel):
    """리뷰 수정 요청. 내용만 바꿀 수 있고, 저장 전에 감성분석을 다시 한다."""

    content: str = Field(min_length=5, max_length=1000)

    @field_validator("content")
    @classmethod
    def _normalize_spaces(cls, value: str) -> str:
        return " ".join(value.split())


class ReviewRead(SQLModel):
    id: int
    comment_count: int = Field(default=0, description="삭제되지 않은 댓글·대댓글 수")
    movie_id: int
    movie_title: str | None
    author_name: str
    content: str
    sentiment: SentimentResult
    created_at: datetime
    removed: bool = Field(
        default=False, description="관리자가 신고 처리해 가린 리뷰인지. true면 content는 안내 문구"
    )


class CommentCreate(SQLModel):
    """댓글 등록 요청. parent_id를 주면 그 댓글에 대한 대댓글이 된다. 작성자는 로그인한 닉네임."""

    content: str = Field(min_length=1, max_length=500)
    parent_id: int | None = Field(default=None, description="대댓글이면 부모 댓글 ID")

    @field_validator("content")
    @classmethod
    def _normalize_spaces(cls, value: str) -> str:
        return " ".join(value.split())


class CommentUpdate(SQLModel):
    content: str = Field(min_length=1, max_length=500)

    @field_validator("content")
    @classmethod
    def _normalize_spaces(cls, value: str) -> str:
        return " ".join(value.split())


class CommentRead(SQLModel):
    id: int
    review_id: int
    parent_id: int | None
    author_name: str
    content: str
    is_deleted: bool
    is_mine: bool = Field(description="요청한 사용자가 쓴 댓글인지 (수정·삭제 가능 여부)")
    removed_by_report: bool = Field(
        default=False, description="신고가 쌓여 삭제 처리된 댓글인지 (is_deleted도 true)"
    )
    reported_by_me: bool = Field(default=False, description="내가 이미 신고한 댓글인지")
    created_at: datetime
    updated_at: datetime | None
    replies: list["CommentRead"] = Field(default_factory=list, description="대댓글 (작성순)")


class RatingRead(SQLModel):
    movie_id: int
    rating: float | None = Field(description="감성 점수 평균 (0~10)")
    review_count: int
    positive_ratio: float | None = Field(description="긍정 리뷰 비율 (0~1)")


class SentimentRequest(SQLModel):
    text: str = Field(min_length=1, max_length=1000)


class SignupRequest(SQLModel):
    """회원가입 요청. 닉네임과 비밀번호만 받는다."""

    nickname: str = Field(min_length=2, max_length=20, description="한글·영문·숫자·밑줄, 2~20자")
    password: str = Field(min_length=8, max_length=64, description="8자 이상")

    model_config = {
        "json_schema_extra": {"examples": [{"nickname": "영화광", "password": "pass1234"}]}
    }

    @field_validator("nickname")
    @classmethod
    def _check_nickname(cls, value: str) -> str:
        value = value.strip()
        if not NICKNAME_PATTERN.fullmatch(value):
            raise ValueError("닉네임은 한글, 영문, 숫자, 밑줄만 쓸 수 있습니다 (2~20자)")
        return value


class LoginRequest(SQLModel):
    nickname: str = Field(min_length=1, max_length=20)
    password: str = Field(min_length=1, max_length=64)


class UserRead(SQLModel):
    id: int
    nickname: str
    is_admin: bool = False


class TokenRead(SQLModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead


class ReportResult(SQLModel):
    report_count: int = Field(description="이 댓글이 받은 신고 수")
    removed: bool = Field(description="이번 신고로 삭제 처리되었는지")
