"""환경 설정. 환경 변수 또는 프로젝트 루트의 .env 파일에서 값을 읽는다."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = f"sqlite:///{BACKEND_DIR / 'cinemood.db'}"
    log_level: str = "INFO"
    tmdb_api_key: str | None = None  # .env의 TMDB_API_KEY를 자동으로 읽음
    sentiment_cache_size: int = 2048  # 감성 결과 LRU 캐시 크기
    seed_demo_data: bool = True  # DB가 비어 있으면 데모 영화·리뷰를 넣는다
    sentiment_model_dir: Path = BACKEND_DIR / "models" / "koelectra-nsmc"


@lru_cache
def get_settings() -> Settings:
    """설정 객체는 한 번만 만들어 재사용한다."""
    return Settings()
