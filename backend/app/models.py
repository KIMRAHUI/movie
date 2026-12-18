"""SQLModel 테이블 모델과 요청·응답 모델."""

from datetime import UTC, date, datetime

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
    created_at: datetime
