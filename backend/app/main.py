import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from sqlalchemy.engine import Engine

from backend.app.config import get_settings
from backend.app.db import build_engine, create_db_and_tables
from backend.app.logging_config import setup_logging
from backend.app.routers import movies

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"

TAGS_METADATA = [
    {"name": "movies", "description": "영화 등록·조회·삭제"},
    {"name": "system", "description": "헬스체크 등 운영용"},
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """서버 시작 시 1회 실행(테이블 생성), 종료 시 정리. @app.on_event는 deprecated."""
    create_db_and_tables(app.state.engine)
    logger.info("CineMood API 시작")
    yield
    logger.info("CineMood API 종료")


def create_app(engine: Engine | None = None) -> FastAPI:
    """앱 팩토리. 테스트에서는 메모리 DB 엔진을 넣어서 만든다."""
    app = FastAPI(
        title="CineMood API",
        version="0.1.0",
        description="영화 정보·리뷰·감성분석 서비스 백엔드",
        openapi_tags=TAGS_METADATA,
        lifespan=lifespan,
    )
    app.state.engine = engine or build_engine(get_settings().database_url)

    @app.middleware("http")
    async def log_requests(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """모든 요청의 메서드·경로·상태 코드·처리 시간을 남긴다."""
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "%s %s -> %d (%.1fms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response

    @app.get("/health", tags=["system"], summary="헬스체크")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(movies.router, prefix=API_PREFIX)
    return app


# 로깅 설정은 진입점에서 한 번만 (create_app 안에서 하면 호출할 때마다 핸들러가 초기화됨)
setup_logging(get_settings().log_level)
app = create_app()
