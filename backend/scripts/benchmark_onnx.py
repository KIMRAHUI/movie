"""감성 분석기 3종(키워드 / ONNX fp32 / ONNX int8)의 정확도·속도·메모리를 비교한다.

- 데이터: NSMC(네이버 영화 리뷰) 테스트셋. 모델 학습에 쓰이지 않은 분할이다.
- 정확도: 긍정 확률이 0.5보다 크면 긍정으로 보고 정답 라벨과 비교한다.
- 속도: 요청 하나를 처리하는 상황(배치 1, 연산 스레드 1)에서 predict 한 번의 시간이다.
  토큰화 시간이 포함되고 캐시는 쓰지 않는다.
- 메모리: 분석기마다 새 프로세스에서 재서 서로 영향을 주지 않게 한다.

    uv run --group export python -m backend.scripts.benchmark_onnx
"""

import argparse
import json
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

import httpx
import numpy as np
import psutil

from backend.app.services.sentiment import (
    KeywordSentimentAnalyzer,
    OnnxSentimentAnalyzer,
    SentimentAnalyzer,
)

NSMC_URL = "https://raw.githubusercontent.com/e9t/nsmc/master/ratings_test.txt"
DATA_PATH = Path("backend/data/nsmc_ratings_test.txt")
DEFAULT_MODEL_DIR = Path("backend/models/koelectra-nsmc")
NAMES = ("keyword", "onnx-int8", "onnx-fp32")
WARMUP = 20


def load_samples(n: int, seed: int = 42) -> list[tuple[str, int]]:
    """NSMC 테스트셋에서 (문장, 라벨) n개를 고정된 시드로 뽑는다. 라벨 1=긍정, 0=부정."""
    if not DATA_PATH.exists():
        DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
        response = httpx.get(NSMC_URL, timeout=60.0, follow_redirects=True)
        response.raise_for_status()
        DATA_PATH.write_bytes(response.content)
    rows: list[tuple[str, int]] = []
    for line in DATA_PATH.read_text(encoding="utf-8").splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) == 3 and parts[1].strip() and parts[2] in ("0", "1"):
            rows.append((parts[1], int(parts[2])))
    return random.Random(seed).sample(rows, n)


def build(name: str, model_dir: Path) -> SentimentAnalyzer:
    if name == "keyword":
        return KeywordSentimentAnalyzer()
    if name == "onnx-int8":
        return OnnxSentimentAnalyzer(model_dir)
    return OnnxSentimentAnalyzer(model_dir, model_file="model.fp32.onnx")


def worker(name: str, n: int, model_dir: Path) -> None:
    """분석기 하나를 측정해서 결과를 JSON 한 줄로 출력한다 (새 프로세스에서 실행됨)."""
    samples = load_samples(n)
    process = psutil.Process()
    rss_before = process.memory_info().rss
    analyzer = build(name, model_dir)
    for text, _ in samples[:WARMUP]:
        analyzer.predict(text)

    correct = 0
    no_signal = 0
    times_ms: list[float] = []
    for text, label in samples:
        start = time.perf_counter()
        result = analyzer.predict(text)
        times_ms.append((time.perf_counter() - start) * 1000)
        correct += int((result.positive_prob > 0.5) == bool(label))
        no_signal += int(result.positive_prob == 0.5)

    rss_after = process.memory_info().rss
    print(
        "RESULT "
        + json.dumps(
            {
                "name": name,
                "n": n,
                "accuracy": correct / n,
                "no_signal": no_signal / n,
                "mean_ms": float(np.mean(times_ms)),
                "p50_ms": float(np.percentile(times_ms, 50)),
                "p95_ms": float(np.percentile(times_ms, 95)),
                "p99_ms": float(np.percentile(times_ms, 99)),
                "rss_mb": rss_after / 1024 / 1024,
                "rss_delta_mb": (rss_after - rss_before) / 1024 / 1024,
            }
        )
    )


def run_worker(name: str, n: int, model_dir: Path) -> dict[str, float | str] | None:
    command = [
        sys.executable,
        "-m",
        "backend.scripts.benchmark_onnx",
        "--worker",
        name,
        "--n",
        str(n),
        "--model-dir",
        str(model_dir),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    for line in completed.stdout.splitlines():
        if line.startswith("RESULT "):
            result: dict[str, float | str] = json.loads(line[len("RESULT ") :])
            return result
    print(f"[{name}] 측정 실패:\n{completed.stderr[-1500:]}")
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=2000, help="평가할 문장 수")
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--worker", choices=NAMES, help="(내부용) 분석기 하나만 측정")
    args = parser.parse_args()

    if args.worker:
        worker(args.worker, args.n, args.model_dir)
        return

    print(
        f"측정 환경: {platform.processor()} / CPU {os.cpu_count()}코어 / "
        f"Python {platform.python_version()}"
    )
    print(f"NSMC 테스트셋에서 {args.n}문장 무작위 추출 (시드 42), 배치 1, 연산 스레드 1\n")
    results = [r for name in NAMES if (r := run_worker(name, args.n, args.model_dir))]

    columns = ["분석기", "정확도", "단서 없음", "평균(ms)", "p50(ms)", "p95(ms)", "p99(ms)"]
    columns += ["메모리(MB)", "모델 로딩 증가(MB)"]
    print("| " + " | ".join(columns) + " |")
    print("|" + " --- |" * len(columns))
    for r in results:
        cells = [
            str(r["name"]),
            f"{float(r['accuracy']):.1%}",
            f"{float(r['no_signal']):.1%}",
            f"{float(r['mean_ms']):.2f}",
            f"{float(r['p50_ms']):.2f}",
            f"{float(r['p95_ms']):.2f}",
            f"{float(r['p99_ms']):.2f}",
            f"{float(r['rss_mb']):.0f}",
            f"{float(r['rss_delta_mb']):.0f}",
        ]
        print("| " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
