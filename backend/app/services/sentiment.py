"""리뷰 감성분석 서비스.

- SentimentAnalyzer: 감성 분석기가 지켜야 할 인터페이스(Protocol).
- KeywordSentimentAnalyzer: 모델 없이 동작하는 키워드 기준선 (모델 파일이 없을 때의 대비책).
- OnnxSentimentAnalyzer: KoELECTRA를 ONNX int8로 변환한 모델로 긍정 확률을 계산한다.
- LimitedSentimentAnalyzer: 동시에 돌리는 추론 개수를 제한한다 (요청 폭주 방어).
- CachedSentimentAnalyzer: 같은 문장은 다시 추론하지 않도록 LRU 캐시로 감싼다.
"""

import logging
import threading
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime as ort
from cachetools import LRUCache
from tokenizers import Tokenizer

from backend.app.models import SentimentLabel, SentimentResult
from backend.app.services.guard import InferenceLimiter

logger = logging.getLogger(__name__)

POSITIVE_THRESHOLD = 0.7  # 이 이상이면 긍정
NEGATIVE_THRESHOLD = 0.3  # 이 이하이면 부정, 사이는 중립
# 온도 보정: NSMC로 학습한 모델은 확률이 0 또는 1 근처로 쏠려서(과신), logit을 이 값으로 나눠
# 실제 정확도에 가까운 확률로 만든다. NSMC 테스트 데이터 4,000건으로 NLL이 최소가 되는 값을
# 찾았고 따로 둔 4,000건에서 NLL 0.419 → 0.274, ECE 0.083 → 0.029로 줄었다.
TEMPERATURE = 2.5


class SentimentAnalyzer(Protocol):
    model_version: str

    def predict(self, text: str) -> SentimentResult: ...


def normalize_text(text: str) -> str:
    return " ".join(text.split())


def to_result(positive_prob: float, model_version: str) -> SentimentResult:
    """긍정 확률(0~1)을 라벨과 점수(0~10)로 바꾼다."""
    prob = min(max(positive_prob, 0.0), 1.0)
    if prob >= POSITIVE_THRESHOLD:
        label = SentimentLabel.POSITIVE
    elif prob <= NEGATIVE_THRESHOLD:
        label = SentimentLabel.NEGATIVE
    else:
        label = SentimentLabel.NEUTRAL
    return SentimentResult(
        label=label,
        positive_prob=round(prob, 4),
        score=round(prob * 10, 2),
        model_version=model_version,
    )


def to_result_3class(probs: np.ndarray, model_version: str) -> SentimentResult:
    """부정·중립·긍정 확률(합 1)을 라벨과 점수(0~10)로 바꾼다.

    라벨은 확률이 가장 큰 클래스이고, 점수는 중립을 절반으로 쳐서 (긍정 + 중립 × 0.5) × 10으로 한다.
    그래야 리뷰 온도 평균이 "중립이 많으면 5점 근처"로 자연스럽게 나온다.
    """
    negative, neutral, positive = (float(p) for p in probs)
    label = (SentimentLabel.NEGATIVE, SentimentLabel.NEUTRAL, SentimentLabel.POSITIVE)[
        int(np.argmax(probs))
    ]
    return SentimentResult(
        label=label,
        positive_prob=round(positive, 4),
        score=round((positive + 0.5 * neutral) * 10, 2),
        model_version=model_version,
    )


class KeywordSentimentAnalyzer:
    """키워드 개수로 긍정 확률을 추정하는 기준선.

    부정 표현을 먼저 찾아 지워서 '재미없'이 '재미'(긍정)로 잡히지 않게 한다.
    """

    model_version = "keyword-baseline-v1"

    NEGATIVE = ("재미없", "노잼", "최악", "지루", "별로", "아깝", "실망", "엉망", "유치", "후회")
    POSITIVE = ("최고", "명작", "감동", "재밌", "재미있", "좋았", "추천", "훌륭", "소름", "완벽")

    def predict(self, text: str) -> SentimentResult:
        rest = normalize_text(text)
        negative = 0
        for word in self.NEGATIVE:
            negative += rest.count(word)
            rest = rest.replace(word, " ")
        positive = sum(rest.count(word) for word in self.POSITIVE)
        # 라플라스 평활: 단서가 하나도 없으면 0.5(중립)
        prob = (positive + 1) / (positive + negative + 2)
        return to_result(prob, self.model_version)


MODEL_FILE = "model.int8.onnx"
TOKENIZER_FILE = "tokenizer.json"
POSITIVE_INDEX = 1  # NSMC(2클래스) 모델의 라벨: 0=부정, 1=긍정
THREE_CLASS = 3  # 3클래스 모델의 라벨: 0=부정, 1=중립, 2=긍정


def softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max()
    exp = np.exp(shifted)
    result: np.ndarray = exp / exp.sum()
    return result


class OnnxSentimentAnalyzer:
    """ONNX Runtime으로 KoELECTRA를 실행한다.

    세션은 서버 시작 때 한 번만 만들고 요청마다 재사용한다. 스레드풀에서 여러 요청이
    동시에 들어와도 세션 호출은 안전하므로, 요청 하나가 쓰는 연산 스레드는 1개로 제한한다.
    """

    model_version = (
        "koelectra-small-nsmc-onnx-int8-calibrated"  # 2클래스일 때. 3클래스는 아래에서 바꾼다
    )
    three_class_version = "koelectra-small-3class-onnx-int8"

    def __init__(
        self,
        model_dir: Path,
        max_length: int = 128,
        intra_op_threads: int = 1,
        model_file: str = MODEL_FILE,
    ) -> None:
        options = ort.SessionOptions()
        options.intra_op_num_threads = intra_op_threads
        self._session = ort.InferenceSession(
            str(model_dir / model_file),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self._tokenizer = Tokenizer.from_file(str(model_dir / TOKENIZER_FILE))
        self._tokenizer.enable_truncation(max_length=max_length)
        # 출력 크기로 2클래스(NSMC)인지 3클래스(중립 포함)인지 알아낸다
        self._three_class = self._session.get_outputs()[0].shape[-1] == THREE_CLASS
        if self._three_class:
            self.model_version = self.three_class_version

    def predict(self, text: str) -> SentimentResult:
        encoded = self._tokenizer.encode(normalize_text(text))
        feed = {
            "input_ids": np.array([encoded.ids], dtype=np.int64),
            "attention_mask": np.array([encoded.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([encoded.type_ids], dtype=np.int64),
        }
        logits = self._session.run(["logits"], feed)[0][0]
        if self._three_class:
            return to_result_3class(softmax(logits), self.model_version)
        return to_result(float(softmax(logits / TEMPERATURE)[POSITIVE_INDEX]), self.model_version)


class LimitedSentimentAnalyzer:
    """추론 동시 실행 수를 제한한다. 캐시 안쪽에 두므로 캐시에 걸린 요청은 자리를 쓰지 않는다."""

    def __init__(self, inner: SentimentAnalyzer, limiter: InferenceLimiter) -> None:
        self.inner = inner
        self.model_version = inner.model_version
        self._limiter = limiter

    def predict(self, text: str) -> SentimentResult:
        with self._limiter.slot():
            return self.inner.predict(text)


class CachedSentimentAnalyzer:
    """같은 문장 재추론을 막는 LRU 캐시.

    def 엔드포인트는 스레드풀에서 동시에 돌기 때문에 캐시 접근은 Lock으로 보호하고,
    추론 자체는 Lock 밖에서 한다.
    """

    def __init__(self, inner: SentimentAnalyzer, maxsize: int = 2048) -> None:
        self.inner = inner
        self.model_version = inner.model_version
        self._cache: LRUCache[str, SentimentResult] = LRUCache(maxsize=maxsize)
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def predict(self, text: str) -> SentimentResult:
        key = normalize_text(text)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self.hits += 1
                return cached
            self.misses += 1
        result = self.inner.predict(key)
        with self._lock:
            self._cache[key] = result
        return result

    def stats(self) -> dict[str, int | float | None]:
        total = self.hits + self.misses
        return {
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round(self.hits / total, 3) if total else None,
            "size": len(self._cache),
            "maxsize": int(self._cache.maxsize),
        }


def load_sentiment_analyzer(
    cache_size: int, model_dir: Path, limiter: InferenceLimiter | None = None
) -> CachedSentimentAnalyzer:
    """서버 시작 시 1회 호출. 모델 파일이 있으면 ONNX, 없으면 키워드 기준선으로 대신한다."""
    analyzer: SentimentAnalyzer
    if (model_dir / MODEL_FILE).exists() and (model_dir / TOKENIZER_FILE).exists():
        analyzer = OnnxSentimentAnalyzer(model_dir)
        logger.info("ONNX 감성 모델 로딩 완료: %s", analyzer.model_version)
    else:
        analyzer = KeywordSentimentAnalyzer()
        logger.warning("모델 파일이 없어 키워드 기준선을 사용합니다: %s", model_dir)
    if limiter is not None:
        analyzer = LimitedSentimentAnalyzer(analyzer, limiter)
    return CachedSentimentAnalyzer(analyzer, maxsize=cache_size)
