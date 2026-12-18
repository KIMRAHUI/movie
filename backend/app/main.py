import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from sqlalchemy.engine import Engine
from sqlmodel import Session

from backend.app.config import get_settings
from backend.app.db import build_engine, create_db_and_tables
from backend.app.logging_config import setup_logging
from backend.app.routers import movies, reviews, tmdb
from backend.app.routers import sentiment as sentiment_api  # 파라미터 이름 sentiment와 충돌 방지
from backend.app.seed import seed_demo_data
from backend.app.services.sentiment import CachedSentimentAnalyzer, load_sentiment_analyzer
from backend.app.services.tmdb import MovieCatalog, TmdbClient

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"

TAGS_METADATA = [
    {"name": "movies", "description": "영화 등록·조회·삭제"},
    {"name": "reviews", "description": "리뷰 등록(감성분석 자동 실행)·조회·삭제"},
    {"name": "ratings", "description": "영화별 평점 (리뷰 감성 점수 평균)"},
    {"name": "sentiment", "description": "감성분석 단독 실행"},
    {"name": "system", "description": "헬스체크 등 운영용"},
    {"name": "tmdb", "description": "TMDB 영화 검색·가져오기"},
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """서버 시작 시 1회 실행(테이블 생성, 모델 로딩), 종료 시 정리. @app.on_event는 deprecated."""
    create_db_and_tables(app.state.engine)
    if app.state.sentiment is None:  # 테스트에서 넣어 준 분석기가 없을 때만 로드
        app.state.sentiment = load_sentiment_analyzer(
            get_settings().sentiment_cache_size, get_settings().sentiment_model_dir
        )
    if app.state.seed_demo:
        with Session(app.state.engine) as session:
            seed_demo_data(session, app.state.sentiment)
    own_client: TmdbClient | None = None
    settings = get_settings()
    if app.state.tmdb is None and settings.tmdb_api_key:  # 키가 있을 때만 실제 클라이언트 생성
        own_client = TmdbClient(settings.tmdb_api_key)
        app.state.tmdb = own_client
    logger.info("CineMood API 시작")
    yield
    if own_client is not None:
        own_client.close()
    logger.info("CineMood API 종료")


def create_app(
    engine: Engine | None = None,
    sentiment: CachedSentimentAnalyzer | None = None,
    catalog: MovieCatalog | None = None,
    seed_demo: bool = False,
) -> FastAPI:
    """앱 팩토리. 테스트에서는 메모리 DB 엔진과 가짜 감성 분석기를 넣어서 만든다."""
    app = FastAPI(
        title="CineMood API",
        version="0.1.0",
        description="영화 정보·리뷰·감성분석 서비스 백엔드",
        openapi_tags=TAGS_METADATA,
        lifespan=lifespan,
    )
    app.state.engine = engine or build_engine(get_settings().database_url)
    app.state.sentiment = sentiment
    app.state.tmdb = catalog
    app.state.seed_demo = seed_demo
    app.include_router(tmdb.router, prefix=API_PREFIX)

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
    app.include_router(reviews.router, prefix=API_PREFIX)
    app.include_router(sentiment_api.router, prefix=API_PREFIX)
    return app


# 로깅 설정은 진입점에서 한 번만 (create_app 안에서 하면 호출할 때마다 핸들러가 초기화됨)
setup_logging(get_settings().log_level)
app = create_app(seed_demo=get_settings().seed_demo_data)
