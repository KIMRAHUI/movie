"""KoELECTRA 감성 모델을 ONNX로 변환하고 int8 동적 양자화까지 수행한다.

변환은 개발 PC에서 한 번만 실행한다. 배포 환경에는 결과 파일(model.int8.onnx, tokenizer.json)만
올리므로 torch/transformers가 필요 없다.

    uv run --group export python -m backend.scripts.export_onnx
    uv run --group export python -m backend.scripts.export_onnx \\
        --model model_3class --out backend/models/koelectra-3class

--model에는 Hugging Face 모델 이름이나 train_3class.py가 저장한 폴더를,
--out에는 결과를 둘 폴더를 준다.
"""

import argparse
import logging
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from torch import nn

MODEL_ID = "daekeun-ml/koelectra-small-v3-nsmc"
OUT_DIR = Path("backend/models/koelectra-nsmc")
INPUT_NAMES = ["input_ids", "attention_mask", "token_type_ids"]
SAMPLES = [
    "정말 재미있게 봤어요. 배우들 연기가 훌륭했습니다",
    "스토리가 지루하고 전개가 엉성해서 별로였어요",
    "시간 가는 줄 모르고 봤네요 강력 추천합니다",
    "돈이 아깝습니다. 다시는 보고 싶지 않아요",
]

logger = logging.getLogger(__name__)


class LogitsOnly(nn.Module):
    """모델 출력을 logits 텐서 하나로 단순화한다 (ONNX 출력 이름을 고정하기 위함)."""

    def __init__(self, model: nn.Module) -> None:
        super().__init__()
        self.model = model

    def forward(
        self, input_ids: torch.Tensor, attention_mask: torch.Tensor, token_type_ids: torch.Tensor
    ) -> torch.Tensor:
        output = self.model(
            input_ids=input_ids, attention_mask=attention_mask, token_type_ids=token_type_ids
        )
        logits: torch.Tensor = output.logits
        return logits


def export_fp32(model: nn.Module, path: Path, vocab_size: int) -> None:
    """PyTorch 모델을 ONNX(fp32)로 내보낸다. 배치와 문장 길이는 가변 축으로 둔다.

    예시 입력은 값이 섞여 있어야 한다. 전부 1로 채우면 변환기가 값을 상수로 굳혀
    틀린 모델이 만들어진다 (실험으로 확인함).
    """
    model.eval()
    ids = torch.randint(5, vocab_size, (2, 16))
    mask = torch.ones_like(ids)
    mask[1, 10:] = 0  # 패딩이 있는 경우도 포함
    token_types = torch.zeros_like(ids)

    batch = torch.export.Dim("batch", min=1, max=64)
    seq = torch.export.Dim("seq", min=2, max=512)
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(
        LogitsOnly(model).eval(),
        (ids, mask, token_types),
        str(path),
        input_names=INPUT_NAMES,
        output_names=["logits"],
        dynamic_shapes={name: {0: batch, 1: seq} for name in INPUT_NAMES},
        opset_version=18,
        dynamo=True,
    )


def quantize_int8(fp32_path: Path, int8_path: Path) -> None:
    """가중치를 int8로 줄인다 (동적 양자화: 활성값은 실행 시점에 변환)."""
    quantize_dynamic(str(fp32_path), str(int8_path), weight_type=QuantType.QInt8)


def run_onnx(session: ort.InferenceSession, encoded: dict[str, np.ndarray]) -> np.ndarray:
    feed = {name: encoded[name].astype(np.int64) for name in INPUT_NAMES}
    logits: np.ndarray = session.run(["logits"], feed)[0]
    return logits


def size_mb(path: Path) -> float:
    total = path.stat().st_size
    data_file = path.with_name(path.name + ".data")  # 가중치가 별도 파일로 저장되는 경우
    if data_file.exists():
        total += data_file.stat().st_size
    return total / 1024 / 1024


def main() -> None:
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    parser = argparse.ArgumentParser(description="감성 모델을 ONNX int8로 변환한다")
    parser.add_argument("--model", default=MODEL_ID, help="모델 이름 또는 저장된 폴더")
    parser.add_argument("--out", type=Path, default=OUT_DIR, help="결과를 저장할 폴더")
    args = parser.parse_args()
    out_dir: Path = args.out

    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    logger.info("모델 로딩: %s", args.model)
    tokenizer = AutoTokenizer.from_pretrained(args.model)
    model = AutoModelForSequenceClassification.from_pretrained(args.model).eval()
    logger.info("라벨 매핑: %s", model.config.id2label)

    out_dir.mkdir(parents=True, exist_ok=True)
    tokenizer.save_pretrained(out_dir)  # tokenizer.json 포함

    fp32_path = out_dir / "model.fp32.onnx"
    int8_path = out_dir / "model.int8.onnx"
    export_fp32(model, fp32_path, model.config.vocab_size)
    quantize_int8(fp32_path, int8_path)
    logger.info("크기: fp32 %.1f MB -> int8 %.1f MB", size_mb(fp32_path), size_mb(int8_path))

    # 변환이 정확한지 PyTorch 결과와 비교한다 (패딩 포함 배치로)
    batch = tokenizer(SAMPLES, padding=True, truncation=True, max_length=128, return_tensors="pt")
    with torch.no_grad():
        ref = model(**batch).logits.numpy()
    encoded = {name: batch[name].numpy() for name in INPUT_NAMES}
    for label, path in (("fp32", fp32_path), ("int8", int8_path)):
        out = run_onnx(ort.InferenceSession(str(path)), encoded)
        logger.info(
            "%s: PyTorch와 logits 최대 차이 %.5f, 예측 일치 %s",
            label,
            float(np.abs(out - ref).max()),
            bool((out.argmax(axis=1) == ref.argmax(axis=1)).all()),
        )
    logger.info("예측(PyTorch): %s", ref.argmax(axis=1).tolist())
    logger.info("완료: %s", out_dir.resolve())


if __name__ == "__main__":
    main()
