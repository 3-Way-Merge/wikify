"""로컬 ONNX INT8 Qwen3 임베딩(다운로드·풀링·추론)."""

from __future__ import annotations

import functools
import hashlib
import os
import sys
import threading
from pathlib import Path

import httpx
import numpy as np
from django.conf import settings

MODEL_ID = "qwen3-embedding-0.6b-onnx-int8"
_BASE_URL = (
    "https://huggingface.co/onnx-community/Qwen3-Embedding-0.6B-ONNX/resolve/"
    "c25a394dd583836952667c12f008335071b3f43d/"
)
_FILES = {
    "model_int8.onnx": (
        "onnx/model_int8.onnx",
        "6d0ea863f78b4a84afa3c7fcba1ec341572b5e28121aef77b7092b1dfdf679c7",
    ),
    "tokenizer.json": (
        "tokenizer.json",
        "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a",
    ),
}
QUERY_PREFIX = (
    "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"
)
_MAX_TOKENS = 2048


def model_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "Wikify"
    elif sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"]) / "Wikify"
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = (Path(xdg) if xdg else Path.home() / ".local" / "share") / "wikify"
    return base / "models" / MODEL_ID


def is_ready() -> bool:
    directory = model_dir()
    return all((directory / name).is_file() for name in _FILES)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prepare() -> Path:
    directory = model_dir()
    directory.mkdir(parents=True, exist_ok=True)
    for name, (remote_path, expected_hash) in _FILES.items():
        dest = directory / name
        if dest.is_file() and _sha256(dest) == expected_hash:
            continue
        part = directory / f"{name}.part"
        digest = hashlib.sha256()
        with httpx.stream(
            "GET", _BASE_URL + remote_path, follow_redirects=True, timeout=60
        ) as response:
            response.raise_for_status()
            with part.open("wb") as handle:
                for chunk in response.iter_bytes():
                    digest.update(chunk)
                    handle.write(chunk)
        if digest.hexdigest() != expected_hash:
            part.unlink()
            raise RuntimeError(f"임베딩 파일 해시 불일치: {name}")
        os.replace(part, dest)
    return directory


def pool(hidden: np.ndarray, dim: int) -> list[float]:
    """마지막 토큰(EOS) 벡터를 앞 dim개로 자르고(MRL) L2 정규화한다. hidden은 [1, T, H]."""
    vector = hidden[0, -1, :dim]
    return (vector / np.linalg.norm(vector)).tolist()


_init_lock = threading.Lock()


@functools.lru_cache(maxsize=1)
def _load():
    import onnxruntime
    from tokenizers import Tokenizer

    directory = model_dir()
    tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
    session = onnxruntime.InferenceSession(
        str(directory / "model_int8.onnx"), providers=["CPUExecutionProvider"]
    )
    return tokenizer, session


def embed(texts: list[str], *, is_query: bool = False) -> list[list[float]] | None:
    if not is_ready():
        return None
    with _init_lock:
        tokenizer, session = _load()
    past_inputs = [item for item in session.get_inputs() if item.name.startswith("past_key_values")]
    vectors: list[list[float]] = []
    for text in texts:
        if is_query:
            text = QUERY_PREFIX + text
        ids = tokenizer.encode(text).ids
        if len(ids) > _MAX_TOKENS:
            ids = [*ids[: _MAX_TOKENS - 1], ids[-1]]
        length = len(ids)
        input_ids = np.array([ids], dtype=np.int64)
        attention_mask = np.ones((1, length), dtype=np.int64)
        position_ids = np.arange(length, dtype=np.int64)[None, :]
        feed = {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
            "position_ids": position_ids,
        }
        # 패딩을 넣은 배치와 단건의 벡터가 달랐다(실측 cos 0.906). 한 개씩 추론해 패딩을 없앤다
        for item in past_inputs:
            feed[item.name] = np.zeros((1, item.shape[1], 0, item.shape[3]), dtype=np.float32)
        hidden = session.run(None, feed)[0]
        vectors.append(pool(hidden, settings.EMBEDDING_DIM))
    return vectors
