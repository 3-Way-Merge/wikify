import hashlib
import json
from types import SimpleNamespace

import numpy as np
import pytest

from search_rag import local_embedding


def test_pool_takes_last_attended_token_and_normalizes():
    hidden = np.arange(2 * 4 * 8, dtype=np.float32).reshape(2, 4, 8)
    hidden[0, 1] = np.array([1, 0, 0, 0, 9, 9, 9, 9], dtype=np.float32)
    hidden[1, 2] = np.array([0, 2, 0, 0, 9, 9, 9, 9], dtype=np.float32)
    mask = np.array([[1, 1, 0, 0], [1, 1, 1, 0]], dtype=np.int64)

    pooled = local_embedding.pool(hidden, mask, dim=4)

    assert pooled.shape == (2, 4)
    assert np.allclose(pooled[0], [1, 0, 0, 0])
    assert np.allclose(pooled[1], [0, 1, 0, 0])
    assert np.allclose(np.linalg.norm(pooled, axis=1), 1.0)


def test_embed_returns_none_when_not_ready(monkeypatch, tmp_path):
    monkeypatch.setattr(local_embedding, "model_dir", lambda: tmp_path)

    assert local_embedding.embed(["x"]) is None


class FakeTokenizer:
    def __init__(self):
        self.seen = []

    def encode(self, text):
        self.seen.append(text)
        return SimpleNamespace(ids=[1, 2, 3])


class FakeSession:
    def __init__(self):
        self.feeds = []

    def get_inputs(self):
        return []

    def run(self, outputs, feed):
        self.feeds.append(feed)
        length = feed["input_ids"].shape[1]
        return [np.random.rand(1, length, 1024).astype(np.float32)]


def test_embed_query_prefix_and_output_shape(monkeypatch, settings):
    settings.EMBEDDING_DIM = 768
    tokenizer = FakeTokenizer()
    session = FakeSession()
    monkeypatch.setattr(local_embedding, "is_ready", lambda: True)
    monkeypatch.setattr(local_embedding, "_load", lambda: (tokenizer, session))

    doc_vectors = local_embedding.embed(["문서"])
    query_vectors = local_embedding.embed(["질문"], is_query=True)

    assert tokenizer.seen[0] == "문서"
    assert tokenizer.seen[1] == local_embedding.QUERY_PREFIX + "질문"
    assert local_embedding.QUERY_PREFIX.startswith("Instruct:")
    for vectors in (doc_vectors, query_vectors):
        vector = np.array(vectors[0])
        assert vector.shape == (768,)
        assert np.isclose(np.linalg.norm(vector), 1.0)
    assert session.feeds[0]["input_ids"].dtype == np.int64
    assert np.array_equal(session.feeds[0]["position_ids"], np.array([[0, 1, 2]]))


def test_prepare_downloads_and_verifies_hash(monkeypatch, tmp_path):
    payload = b"model-bytes"
    expected_hash = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(local_embedding, "model_dir", lambda: tmp_path)
    monkeypatch.setattr(
        local_embedding,
        "_FILES",
        {"model_int8.onnx": ("onnx/model_int8.onnx", expected_hash)},
    )

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self):
            yield payload

    monkeypatch.setattr(local_embedding.httpx, "stream", lambda *a, **kw: FakeResponse())

    assert local_embedding.prepare() == tmp_path
    assert (tmp_path / "model_int8.onnx").read_bytes() == payload
    assert not (tmp_path / "model_int8.onnx.part").exists()


def test_prepare_rejects_wrong_hash(monkeypatch, tmp_path):
    monkeypatch.setattr(local_embedding, "model_dir", lambda: tmp_path)
    monkeypatch.setattr(
        local_embedding,
        "_FILES",
        {"tokenizer.json": ("tokenizer.json", "0" * 64)},
    )

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            return None

        def iter_bytes(self):
            yield json.dumps({"bad": True}).encode()

    monkeypatch.setattr(local_embedding.httpx, "stream", lambda *a, **kw: FakeResponse())

    with pytest.raises(RuntimeError):
        local_embedding.prepare()
    assert not (tmp_path / "tokenizer.json").exists()
    assert not (tmp_path / "tokenizer.json.part").exists()
