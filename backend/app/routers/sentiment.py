"""감성분석 단독 API와 캐시 상태 조회."""

from typing import Any

from fastapi import APIRouter

from backend.app.deps import SentimentDep
from backend.app.models import SentimentRequest, SentimentResult

router = APIRouter(tags=["sentiment"])


@router.post(
    "/sentiment/analyze",
    response_model=SentimentResult,
    summary="텍스트 감성분석 (저장 안 함)",
    description="리뷰를 저장하지 않고 감성만 분석합니다. 모델 동작 확인·시연용입니다.",
    responses={
        429: {"description": "요청이 너무 많음 (Retry-After 헤더 참고)"},
        503: {"description": "감성분석 모델이 바쁨 (Retry-After 헤더 참고)"},
    },
)
def analyze(payload: SentimentRequest, sentiment: SentimentDep) -> SentimentResult:
    return sentiment.predict(payload.text)


@router.get(
    "/system/cache-stats",
    tags=["system"],
    summary="캐시 적중률 조회",
    description="감성분석 LRU 캐시의 hits·misses·적중률을 돌려줍니다 (보고서용).",
)
def cache_stats(sentiment: SentimentDep) -> dict[str, Any]:
    return {"sentiment": sentiment.stats(), "sentiment_model": sentiment.model_version}
