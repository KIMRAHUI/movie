from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.models import SentimentLabel
from backend.app.services.sentiment import (
    CachedSentimentAnalyzer,
    KeywordSentimentAnalyzer,
    load_sentiment_analyzer,
    to_result,
)


@pytest.mark.parametrize(
    ("prob", "label", "score"),
    [
        (0.95, SentimentLabel.POSITIVE, 9.5),
        (0.6, SentimentLabel.POSITIVE, 6.0),
        (0.5, SentimentLabel.NEUTRAL, 5.0),
        (0.4, SentimentLabel.NEGATIVE, 4.0),
        (1.7, SentimentLabel.POSITIVE, 10.0),  # 범위를 벗어난 값은 잘라낸다
    ],
)
def test_to_result_thresholds(prob: float, label: SentimentLabel, score: float) -> None:
    result = to_result(prob, "test")

    assert result.label == label
    assert result.score == score


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("인생 최고의 명작, 강력 추천합니다", SentimentLabel.POSITIVE),
        ("재미없고 지루했어요", SentimentLabel.NEGATIVE),  # '재미없'이 '재미'로 잡히면 안 됨
        ("오늘 극장에 다녀왔습니다", SentimentLabel.NEUTRAL),
    ],
)
def test_keyword_baseline(text: str, label: SentimentLabel) -> None:
    assert KeywordSentimentAnalyzer().predict(text).label == label


def test_cache_skips_repeated_inference() -> None:
    analyzer = CachedSentimentAnalyzer(KeywordSentimentAnalyzer(), maxsize=10)

    analyzer.predict("정말 최고")
    analyzer.predict("정말   최고")  # 공백만 다른 문장도 같은 캐시 키

    assert analyzer.stats()["hits"] == 1
    assert analyzer.stats()["misses"] == 1


def test_analyze_endpoint_and_cache_stats(client: TestClient) -> None:
    first = client.post("/api/v1/sentiment/analyze", json={"text": "좋아요"})
    client.post("/api/v1/sentiment/analyze", json={"text": "좋아요"})
    stats = client.get("/api/v1/system/cache-stats").json()

    assert first.json()["label"] == "positive"
    assert stats["sentiment"]["hits"] == 1
    assert stats["sentiment_model"] == "fake-v1"


def test_missing_model_files_fall_back_to_keyword_baseline(tmp_path: Path) -> None:
    analyzer = load_sentiment_analyzer(10, tmp_path)

    assert analyzer.model_version == KeywordSentimentAnalyzer.model_version
