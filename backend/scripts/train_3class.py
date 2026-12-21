"""KoELECTRA 감성 모델을 긍정·중립·부정 3클래스로 다시 학습한다 (Colab 또는 개발 PC에서 한 번 실행).

NSMC에는 중립 리뷰가 없어서 중립 학습 데이터를 두 가지로 만든다.
  1) 혼합 리뷰: NSMC의 긍정 문장과 부정 문장을 "~는 좋았다. 하지만 ~는 별로였다"처럼 이어 붙인다.
  2) 직접 쓴 밋밋한 리뷰: neutral_train.txt ("그냥 보통이었어요" 같은 표현).
연결어가 중립의 단서가 되지 않도록, 같은 연결어로 이은 긍정+긍정, 부정+부정 문장도
긍정, 부정으로 함께 학습한다. 평가는 NSMC 테스트 데이터로 만든 혼합 문장과 따로 쓴
neutral_eval.txt로 한다 (학습 데이터와 겹치지 않는다).

    uv run --group export python -m backend.scripts.train_3class --out model_3class

학습이 끝나면 backend.scripts.export_onnx로 ONNX int8로 바꿔 backend/models/koelectra-3class에 둔다.
"""

import argparse
import json
import random
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

NSMC_URL = "https://raw.githubusercontent.com/e9t/nsmc/master/ratings_{}.txt"
NEG, NEU, POS = 0, 1, 2
LABELS = {NEG: "부정", NEU: "중립", POS: "긍정"}
CONTRAST = ["근데", "그런데", "하지만", "그래도", "다만", "그치만"]
SAME = ["그리고", "게다가", "또", "그래서"]


def load_nsmc(kind: str, cache: Path) -> list[tuple[str, int]]:
    path = cache / f"nsmc_{kind}.txt"
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(NSMC_URL.format(kind), path)
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) == 3 and parts[1].strip():
            rows.append((" ".join(parts[1].split()), int(parts[2])))
    return rows


def clauses(rows: list[tuple[str, int]], label: int) -> list[str]:
    """이어 붙이기 좋은 짧은 문장만 고른다."""
    return [t for t, y in rows if y == label and 8 <= len(t) <= 40]


def join(a: str, b: str, connector: str, rng: random.Random) -> str:
    a = a.rstrip(".!? ")
    return f"{a}. {connector} {b}" if rng.random() < 0.5 else f"{a} {connector} {b}"


def build_pairs(
    rows: list[tuple[str, int]], n_mixed: int, n_same: int, rng: random.Random
) -> list[tuple[str, int]]:
    pos, neg = clauses(rows, 1), clauses(rows, 0)
    out: list[tuple[str, int]] = []
    for _ in range(n_mixed):  # 긍정과 부정이 섞임 -> 중립
        a, b = rng.choice(pos), rng.choice(neg)
        if rng.random() < 0.5:
            a, b = b, a
        out.append((join(a, b, rng.choice(CONTRAST), rng), NEU))
    for _ in range(n_same):  # 같은 방향 -> 그대로 긍정/부정 (연결어가 단서가 되지 않게)
        for pool, label in ((pos, POS), (neg, NEG)):
            a, b = rng.sample(pool, 2)
            out.append((join(a, b, rng.choice(CONTRAST + SAME), rng), label))
    return out


def read_lines(path: Path) -> list[str]:
    return [x.strip() for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def build_train(
    here: Path, cache: Path, per_class: int, n_mixed: int, n_same: int, hand_weight: int, seed: int
) -> list[tuple[str, int]]:
    rng = random.Random(seed)
    rows = load_nsmc("train", cache)
    singles = [(t, y) for t, y in rows if len(t) <= 100]
    rng.shuffle(singles)
    data = [(t, POS if y == 1 else NEG) for t, y in singles if y == 1][:per_class]
    data += [(t, NEG) for t, y in singles if y == 0][:per_class]
    data += build_pairs(rows, n_mixed, n_same, rng)
    data += [(t, NEU) for t in read_lines(here / "neutral_train.txt")] * hand_weight
    rng.shuffle(data)
    return data


def batches(data: list[tuple[str, int]], size: int) -> Iterator[tuple[list[str], torch.Tensor]]:
    for i in range(0, len(data), size):
        chunk = data[i : i + size]
        yield [t for t, _ in chunk], torch.tensor([y for _, y in chunk])


@torch.no_grad()
def predict(model: Any, tok: Any, texts: list[str], max_len: int, device: str) -> np.ndarray:
    model.eval()
    out = []
    for i in range(0, len(texts), 128):
        enc = tok(
            texts[i : i + 128],
            padding=True,
            truncation=True,
            max_length=max_len,
            return_tensors="pt",
        )
        enc = {k: v.to(device) for k, v in enc.items()}
        out.append(torch.softmax(model(**enc).logits, dim=-1).cpu().numpy())
    return np.concatenate(out)


def evaluate(
    model: Any, tok: Any, here: Path, cache: Path, max_len: int, device: str, seed: int
) -> dict[str, Any]:
    rng = random.Random(seed + 1)
    test = load_nsmc("test", cache)
    rng.shuffle(test)
    binary = [(t, y) for t, y in test if len(t) <= 100][:4000]
    probs = predict(model, tok, [t for t, _ in binary], max_len, device)
    y = np.array([POS if lab == 1 else NEG for _, lab in binary])
    pred = probs.argmax(1)
    two = np.where(probs[:, POS] >= probs[:, NEG], POS, NEG)  # 중립을 빼고 긍정/부정만 비교
    mixed = build_pairs(test, 400, 200, rng)  # 학습에 쓰지 않은 NSMC 테스트 문장으로 만든다
    mx_probs = predict(model, tok, [t for t, _ in mixed], max_len, device)
    mx_y = np.array([lab for _, lab in mixed])
    hand = read_lines(here / "neutral_eval.txt")
    hd = predict(model, tok, hand, max_len, device).argmax(1)
    cm = np.zeros((3, 3), dtype=int)
    for t, p in zip(mx_y, mx_probs.argmax(1), strict=True):
        cm[t][p] += 1
    return {
        "nsmc_3class_accuracy": round(float((pred == y).mean()), 4),
        "nsmc_binary_accuracy_ignoring_neutral": round(float((two == y).mean()), 4),
        "nsmc_predicted_neutral_ratio": round(float((pred == NEU).mean()), 4),
        "mixed_test_accuracy": round(float((mx_probs.argmax(1) == mx_y).mean()), 4),
        "mixed_test_confusion_rows_true_cols_pred(부정,중립,긍정)": cm.tolist(),
        "handwritten_neutral_recall": round(float((hd == NEU).mean()), 4),
        "handwritten_neutral_n": len(hand),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="daekeun-ml/koelectra-small-v3-nsmc")
    ap.add_argument("--out", default="model_3class")
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--max-len", type=int, default=64)
    ap.add_argument("--per-class", type=int, default=6000)
    ap.add_argument("--mixed", type=int, default=3000)
    ap.add_argument("--same", type=int, default=1000)
    ap.add_argument("--hand-weight", type=int, default=8)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--cache", default="nsmc_cache")
    ap.add_argument("--smoke", action="store_true", help="아주 작은 설정으로 코드만 확인")
    args = ap.parse_args()
    if args.smoke:
        args.per_class, args.mixed, args.same, args.epochs = 60, 40, 20, 1

    here, cache = Path(__file__).parent, Path(args.cache)
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print("device:", device)

    tok = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForSequenceClassification.from_pretrained(
        args.base,
        num_labels=3,
        ignore_mismatched_sizes=True,  # 분류기 층만 3개 출력으로 새로 만든다
        id2label=LABELS,
        label2id={v: k for k, v in LABELS.items()},
    ).to(device)

    train = build_train(
        here, cache, args.per_class, args.mixed, args.same, args.hand_weight, args.seed
    )
    counts = {LABELS[k]: sum(1 for _, y in train if y == k) for k in LABELS}
    print("학습 데이터:", len(train), counts)

    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    steps = args.epochs * ((len(train) + args.batch - 1) // args.batch)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1.0, (s + 1) / (0.06 * steps)) * max(0.0, 1 - s / steps)
    )
    step = 0
    for epoch in range(args.epochs):
        random.shuffle(train)
        model.train()
        total = 0.0
        for texts, labels in batches(train, args.batch):
            enc = tok(
                texts, padding=True, truncation=True, max_length=args.max_len, return_tensors="pt"
            )
            loss = model(**{k: v.to(device) for k, v in enc.items()}, labels=labels.to(device)).loss
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            opt.zero_grad()
            total += loss.item()
            step += 1
            if step % 100 == 0:
                print(f"epoch {epoch + 1} step {step}/{steps} loss {total / 100:.4f}")
                total = 0.0

    metrics = evaluate(model, tok, here, cache, args.max_len, device, args.seed)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    out = Path(args.out)
    model.save_pretrained(out)
    tok.save_pretrained(out)
    (out / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("저장:", out.resolve())


if __name__ == "__main__":
    main()
