"""환경 설정. 환경 변수 또는 프로젝트 루트의 .env 파일에서 값을 읽는다."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SECRET_KEY = "dev-only-secret-key-change-me-in-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = f"sqlite:///{BACKEND_DIR / 'cinemood.db'}"
    log_level: str = "INFO"
    tmdb_api_key: str | None = None  # .env의 TMDB_API_KEY를 자동으로 읽음
    sentiment_cache_size: int = 2048
    seed_demo_data: bool = True  # DB가 비어 있으면 데모 영화·리뷰를 넣는다
    guard_enabled: bool = True  # 요청 폭주 방어(속도 제한·중복 차단·추론 제한) 켜기
    rate_limit_read_burst: float = 60
    rate_limit_read_per_second: float = 20
    rate_limit_write_burst: float = 10
    rate_limit_write_per_second: float = 1
    duplicate_review_window_seconds: float = 60
    max_concurrent_inference: int = 4
    inference_wait_seconds: float = 2.0
    secret_key: str = (
        DEFAULT_SECRET_KEY  # 로그인 토큰 서명 키. 배포에서는 SECRET_KEY 환경 변수로 바꾼다
    )
    token_expire_hours: int = 12  # 로그인 토큰 유효 시간
    admin_nicknames: Annotated[list[str], NoDecode] = Field(
        default_factory=list
    )  # 관리자 닉네임 목록(쉼표 구분)
    admin_password: str | None = None  # 시작 시 첫 번째 관리자 계정 시드에 쓰는 비밀번호
    sentiment_model_dir: Path = BACKEND_DIR / "models" / "koelectra-3class"

    @field_validator("admin_nicknames", mode="before")
    @classmethod
    def _parse_admin_nicknames(cls, value: Any) -> list[str]:
        """쉼표로 구분된 환경 변수 문자열을 닉네임 목록으로 바꾼다."""
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [name.strip() for name in value.split(",") if name.strip()]
        if isinstance(value, list):
            return [str(name).strip() for name in value if str(name).strip()]
        raise ValueError("admin_nicknames는 문자열 또는 문자열 목록이어야 합니다")


@lru_cache
def get_settings() -> Settings:
    """설정 객체는 한 번만 만들어 재사용한다."""
    return Settings()
