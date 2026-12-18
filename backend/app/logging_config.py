"""로깅 설정. 앱 진입점에서 setup_logging()을 한 번 호출한다."""

import logging
import logging.config
import os

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def setup_logging(level: str | None = None) -> None:
    """루트 로거에 콘솔 핸들러를 붙인다. 레벨은 인자 > 환경 변수 LOG_LEVEL > INFO 순."""
    log_level = (level or os.getenv("LOG_LEVEL", "INFO")).upper()
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,  # uvicorn 등 이미 만들어진 로거를 끄지 않음
            "formatters": {
                "default": {"format": LOG_FORMAT, "datefmt": "%Y-%m-%d %H:%M:%S"},
            },
            "handlers": {
                "console": {"class": "logging.StreamHandler", "formatter": "default"},
            },
            "root": {"level": log_level, "handlers": ["console"]},
            "loggers": {
                # 외부 라이브러리의 자세한 로그는 경고 이상만
                "sqlalchemy.engine": {"level": "WARNING"},
                "httpx": {"level": "WARNING"},
            },
        }
    )
