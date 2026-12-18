"""SQLModel 테이블 모델과 요청·응답 모델."""

from datetime import UTC, date, datetime
from enum import StrEnum

from pydantic import field_validator
from sqlmodel import Field, Relationship, SQLModel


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


class SentimentResult(SQLModel):
    label: SentimentLabel
    positive_prob: float = Field(description="긍정 확률 (0~1)")
    score: float = Field(description="감성 점수 = 긍정 확률 × 10")
    model_version: str


class ReviewCreate(ReviewBase):
    """리뷰 등록 요청. 미션 입력: 영화 선택(movie_id), 작성자 이름, 리뷰 내용."""

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "movie_id": 1,
                    "author_name": "영화광",
                    "content": "배우들 연기가 미쳤고 마지막 20분은 소름이었어요",
                }
            ]
        }
    }

    @field_validator("author_name", "content")
    @classmethod
    def _normalize_spaces(cls, value: str) -> str:
        """연속 공백·줄바꿈을 공백 하나로 정리한다."""
        return " ".join(value.split())


class ReviewRead(SQLModel):
    id: int
    movie_id: int
    movie_title: str | None
    author_name: str
    content: str
    sentiment: SentimentResult
    created_at: datetime


class RatingRead(SQLModel):
    movie_id: int
    rating: float | None = Field(description="감성 점수 평균 (0~10)")
    review_count: int
    positive_ratio: float | None = Field(description="긍정 리뷰 비율 (0~1)")


class SentimentRequest(SQLModel):
    text: str = Field(min_length=1, max_length=1000)
