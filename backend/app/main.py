import logging
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine
from sqlmodel import Session

from backend.app.config import DEFAULT_SECRET_KEY, Settings, get_settings
from backend.app.db import build_engine, create_db_and_tables
from backend.app.logging_config import setup_logging
from backend.app.routers import auth, comments, genres, movies, reviews, tmdb, watchlist
from backend.app.routers import sentiment as sentiment_api  # 파라미터 이름 sentiment와 충돌 방지
from backend.app.seed import seed_admin_user, seed_demo_data
from backend.app.services.guard import (
    BusyError,
    Clock,
    DuplicateGuard,
    GuardConfig,
    InferenceLimiter,
    TokenBucketLimiter,
)
from backend.app.services.sentiment import CachedSentimentAnalyzer, load_sentiment_analyzer
from backend.app.services.tmdb import MovieCatalog, TmdbClient

logger = logging.getLogger(__name__)

API_PREFIX = "/api/v1"
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CLIENT_ID_HEADER = "x-client-id"

TAGS_METADATA = [
    {"name": "auth", "description": "회원가입·로그인 (닉네임+비밀번호, JWT 토큰)"},
    {"name": "movies", "description": "영화 등록·조회·삭제"},
    {"name": "watchlist", "description": "보고싶은 영화 담기·취소·목록 (로그인 필요)"},
    {"name": "genres", "description": "장르별 영화 수"},
    {"name": "reviews", "description": "리뷰 등록(로그인 필요, 감성분석 자동 실행)·조회·수정·삭제"},
    {
        "name": "comments",
        "description": "리뷰 댓글·대댓글 (내가 쓴 댓글만 수정·삭제, 신고 3회면 삭제 처리)",
    },
    {"name": "ratings", "description": "영화별 평점 (리뷰 감성 점수 평균)"},
    {"name": "tmdb", "description": "TMDB 영화 검색·가져오기"},
    {"name": "sentiment", "description": "감성분석 단독 실행"},
    {"name": "system", "description": "헬스체크 등 운영용"},
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """서버 시작 시 1회 실행(테이블 생성, 모델 로딩), 종료 시 정리. @app.on_event는 deprecated."""
    create_db_and_tables(app.state.engine)
    if app.state.sentiment is None:  # 테스트에서 넣어 준 분석기가 없을 때만 로드
        app.state.sentiment = load_sentiment_analyzer(
            get_settings().sentiment_cache_size,
            get_settings().sentiment_model_dir,
            app.state.inference_limiter,
        )
    settings = get_settings()
    with Session(app.state.engine) as session:
        if app.state.seed_demo:
            seed_demo_data(session, app.state.sentiment)
        seed_admin_user(session, settings)
    own_client: TmdbClient | None = None
    if app.state.tmdb is None and settings.tmdb_api_key:  # 키가 있을 때만 실제 클라이언트 생성
        own_client = TmdbClient(settings.tmdb_api_key)
        app.state.tmdb = own_client
    if settings.secret_key == DEFAULT_SECRET_KEY:
        logger.warning("SECRET_KEY가 기본값입니다. 배포할 때는 환경 변수로 바꾸세요")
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
    guard: GuardConfig | None = None,
    clock: Clock = time.monotonic,
) -> FastAPI:
    """앱 팩토리. 테스트에서는 메모리 DB 엔진과 가짜 감성 분석기를 넣어서 만든다.

    guard를 주면 요청 폭주 방어(속도 제한·중복 리뷰 차단·추론 동시 실행 제한)가 켜진다.
    기본값은 꺼짐이라 기존 테스트는 영향이 없고, 실제 서버는 맨 아래에서 설정값으로 켠다.
    """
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

    read_limiter: TokenBucketLimiter | None = None
    write_limiter: TokenBucketLimiter | None = None
    app.state.duplicates = None
    app.state.inference_limiter = None
    if guard is not None:
        read_limiter = TokenBucketLimiter(guard.read_burst, guard.read_per_second, clock)
        write_limiter = TokenBucketLimiter(guard.write_burst, guard.write_per_second, clock)
        app.state.duplicates = DuplicateGuard(guard.duplicate_window_seconds, clock)
        app.state.inference_limiter = InferenceLimiter(
            guard.max_concurrent_inference, guard.inference_wait_seconds
        )

    @app.exception_handler(BusyError)
    async def busy_handler(request: Request, exc: BusyError) -> JSONResponse:
        logger.warning("추론 자리 없음: %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=503,
            content={"detail": "감성분석 서버가 바쁩니다. 잠시 후 다시 시도해 주세요"},
            headers={"Retry-After": str(exc.retry_after)},
        )

    # 나중에 등록한 미들웨어가 바깥쪽이라, 로깅(아래)이 429 응답까지 기록하도록 먼저 등록한다
    @app.middleware("http")
    async def rate_limit(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """클라이언트별 요청 속도를 제한한다. /api/ 아래 경로만 대상이고 읽기·쓰기를 따로 센다."""
        if read_limiter is None or write_limiter is None:
            return await call_next(request)
        if not request.url.path.startswith(API_PREFIX):
            return await call_next(request)
        # Streamlit이 사용자 세션마다 X-Client-Id를 보내 준다. 없으면 접속 주소로 구분한다.
        client_id = request.headers.get(CLIENT_ID_HEADER, "")[:64]
        if not client_id:
            client_id = request.client.host if request.client else "unknown"
        limiter = write_limiter if request.method in WRITE_METHODS else read_limiter
        wait = limiter.acquire(client_id)
        if wait > 0:
            retry_after = math.ceil(wait)
            logger.warning(
                "요청 제한: client=%s %s %s retry_after=%ds",
                client_id,
                request.method,
                request.url.path,
                retry_after,
            )
            return JSONResponse(
                status_code=429,
                content={"detail": f"요청이 너무 많습니다. {retry_after}초 후 다시 시도해 주세요"},
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)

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
    def health() -> dict[str, str | None]:
        analyzer: CachedSentimentAnalyzer | None = app.state.sentiment
        return {"status": "ok", "model_version": analyzer.model_version if analyzer else None}

    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(movies.router, prefix=API_PREFIX)
    app.include_router(watchlist.router, prefix=API_PREFIX)
    app.include_router(genres.router, prefix=API_PREFIX)
    app.include_router(reviews.router, prefix=API_PREFIX)
    app.include_router(comments.router, prefix=API_PREFIX)
    app.include_router(tmdb.router, prefix=API_PREFIX)
    app.include_router(sentiment_api.router, prefix=API_PREFIX)
    return app


# 로깅 설정은 진입점에서 한 번만 (create_app 안에서 하면 호출할 때마다 핸들러가 초기화됨)
setup_logging(get_settings().log_level)


def guard_config_from(settings: Settings) -> GuardConfig | None:
    """설정값으로 방어 설정을 만든다. guard_enabled=false면 방어를 끈다."""
    if not settings.guard_enabled:
        return None
    return GuardConfig(
        read_burst=settings.rate_limit_read_burst,
        read_per_second=settings.rate_limit_read_per_second,
        write_burst=settings.rate_limit_write_burst,
        write_per_second=settings.rate_limit_write_per_second,
        duplicate_window_seconds=settings.duplicate_review_window_seconds,
        max_concurrent_inference=settings.max_concurrent_inference,
        inference_wait_seconds=settings.inference_wait_seconds,
    )


app = create_app(seed_demo=get_settings().seed_demo_data, guard=guard_config_from(get_settings()))
