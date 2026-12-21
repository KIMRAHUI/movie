from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app.models import SentimentLabel
from backend.app.services.sentiment import (
    CachedSentimentAnalyzer,
    KeywordSentimentAnalyzer,
    OnnxSentimentAnalyzer,
    load_sentiment_analyzer,
    to_result,
    to_result_3class,
)


@pytest.mark.parametrize(
    ("prob", "label", "score"),
    [
        (0.95, SentimentLabel.POSITIVE, 9.5),
        (0.7, SentimentLabel.POSITIVE, 7.0),
        (0.6, SentimentLabel.NEUTRAL, 6.0),
        (0.5, SentimentLabel.NEUTRAL, 5.0),
        (0.4, SentimentLabel.NEUTRAL, 4.0),
        (0.3, SentimentLabel.NEGATIVE, 3.0),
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


@pytest.mark.parametrize(
    ("probs", "label", "score"),
    [
        ([0.05, 0.05, 0.9], SentimentLabel.POSITIVE, 9.25),
        ([0.9, 0.05, 0.05], SentimentLabel.NEGATIVE, 0.75),
        ([0.1, 0.8, 0.1], SentimentLabel.NEUTRAL, 5.0),
        ([0.3, 0.4, 0.3], SentimentLabel.NEUTRAL, 5.0),
    ],
)
def test_to_result_3class_uses_argmax_and_half_neutral(
    probs: list[float], label: SentimentLabel, score: float
) -> None:
    result = to_result_3class(np.array(probs), "test")

    assert result.label == label
    assert result.score == score
    assert result.positive_prob == round(probs[2], 4)


class FakeSession:
    """ONNX 세션 대신 정해 둔 logits를 돌려준다."""

    def __init__(self, logits: list[float]) -> None:
        self.logits = logits

    def get_outputs(self) -> list[SimpleNamespace]:
        return [SimpleNamespace(shape=["batch", len(self.logits)])]

    def run(self, _names: list[str], _feed: dict[str, np.ndarray]) -> list[np.ndarray]:
        return [np.array([self.logits])]


class FakeTokenizer:
    def encode(self, _text: str) -> SimpleNamespace:
        return SimpleNamespace(ids=[1, 2, 3], attention_mask=[1, 1, 1], type_ids=[0, 0, 0])


def make_onnx_analyzer(logits: list[float]) -> OnnxSentimentAnalyzer:
    analyzer = OnnxSentimentAnalyzer.__new__(OnnxSentimentAnalyzer)
    analyzer._session = FakeSession(logits)
    analyzer._tokenizer = FakeTokenizer()  # type: ignore[assignment]
    analyzer._three_class = len(logits) == 3
    if analyzer._three_class:
        analyzer.model_version = analyzer.three_class_version
    return analyzer


def test_onnx_analyzer_reads_three_class_output() -> None:
    result = make_onnx_analyzer([0.0, 5.0, 0.0]).predict("그냥 그랬어요")

    assert result.label == SentimentLabel.NEUTRAL
    assert result.model_version == OnnxSentimentAnalyzer.three_class_version


def test_onnx_analyzer_keeps_two_class_calibration() -> None:
    # logit 차이 6.0을 온도 2.5로 나눠 확률 0.917이 된다 (보정 전에는 0.998)
    result = make_onnx_analyzer([0.0, 6.0]).predict("재밌었어요")

    assert result.label == SentimentLabel.POSITIVE
    assert 0.9 < result.positive_prob < 0.93
    assert result.model_version == OnnxSentimentAnalyzer.model_version
