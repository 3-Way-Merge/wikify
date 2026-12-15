import hashlib
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import numpy as np
import pytest

from search_rag import local_embedding


def test_pool_takes_last_token_and_normalizes():
    hidden = np.arange(1 * 3 * 4, dtype=np.float32).reshape(1, 3, 4)
    hidden[0, 1] = np.array([1, 0, 0, 0], dtype=np.float32)
    hidden[0, 2] = np.array([3, 4, 9, 9], dtype=np.float32)

    pooled = local_embedding.pool(hidden, dim=2)

    assert np.allclose(pooled, [0.6, 0.8])
    assert np.isclose(np.linalg.norm(pooled), 1.0)


def test_embed_returns_none_when_not_ready(monkeypatch, tmp_path):
    monkeypatch.setattr(local_embedding, "model_dir", lambda: tmp_path)
    assert local_embedding.embed(["x"]) is None


def _mock_model(monkeypatch, ids):
    seen = []
    tokenizer = Mock()
    tokenizer.encode.side_effect = lambda text: seen.append(text) or SimpleNamespace(ids=ids)
    session = Mock()
    session.get_inputs.return_value = []
    session.run.side_effect = lambda outputs, feed: [
        np.ones((1, feed["input_ids"].shape[1], 1024), dtype=np.float32)
    ]
    monkeypatch.setattr(local_embedding, "is_ready", lambda: True)
    monkeypatch.setattr(local_embedding, "_load", lambda: (tokenizer, session))
    return seen, session


def test_embed_query_prefix_and_output_shape(monkeypatch, settings):
    settings.EMBEDDING_DIM = 768
    seen, session = _mock_model(monkeypatch, [1, 2, 3])

    doc_vectors = local_embedding.embed(["문서"])
    query_vectors = local_embedding.embed(["질문"], is_query=True)

    assert seen == ["문서", local_embedding.QUERY_PREFIX + "질문"]
    assert local_embedding.QUERY_PREFIX.startswith("Instruct:")
    for vectors in (doc_vectors, query_vectors):
        vector = np.array(vectors[0])
        assert vector.shape == (768,)
        assert np.isclose(np.linalg.norm(vector), 1.0)
    feed = session.run.call_args_list[0].args[1]
    assert feed["input_ids"].dtype == np.int64
    assert np.array_equal(feed["position_ids"], np.array([[0, 1, 2]]))


def test_embed_truncates_long_ids_keeping_last_token(monkeypatch, settings):
    settings.EMBEDDING_DIM = 768
    ids = [*range(1, local_embedding._MAX_TOKENS + 5), 999999]
    _, session = _mock_model(monkeypatch, ids)

    local_embedding.embed(["긴 문서"])

    feed = session.run.call_args.args[1]
    assert feed["input_ids"].shape[1] == local_embedding._MAX_TOKENS
    assert feed["input_ids"][0, -1] == 999999


def _fake_response(payload):
    response = MagicMock()
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    response.iter_bytes.return_value = [payload]
    return response


def test_prepare_downloads_and_verifies_hash(monkeypatch, tmp_path):
    payload = b"model-bytes"
    monkeypatch.setattr(local_embedding, "model_dir", lambda: tmp_path)
    files = {"model_int8.onnx": ("onnx/model_int8.onnx", hashlib.sha256(payload).hexdigest())}
    monkeypatch.setattr(local_embedding, "_FILES", files)
    monkeypatch.setattr(local_embedding.httpx, "stream", lambda *a, **kw: _fake_response(payload))

    assert local_embedding.prepare() == tmp_path
    assert (tmp_path / "model_int8.onnx").read_bytes() == payload
    assert not (tmp_path / "model_int8.onnx.part").exists()


def test_prepare_rejects_wrong_hash(monkeypatch, tmp_path):
    monkeypatch.setattr(local_embedding, "model_dir", lambda: tmp_path)
    files = {"tokenizer.json": ("tokenizer.json", "0" * 64)}
    monkeypatch.setattr(local_embedding, "_FILES", files)
    monkeypatch.setattr(local_embedding.httpx, "stream", lambda *a, **kw: _fake_response(b"bad"))

    with pytest.raises(RuntimeError):
        local_embedding.prepare()
    assert not (tmp_path / "tokenizer.json").exists()
    assert not (tmp_path / "tokenizer.json.part").exists()


def test_prepare_rechecks_existing_files(monkeypatch, tmp_path):
    good, fresh = b"good", b"fresh"
    (tmp_path / "model_int8.onnx").write_bytes(good)
    (tmp_path / "tokenizer.json").write_bytes(b"corrupt")
    monkeypatch.setattr(local_embedding, "model_dir", lambda: tmp_path)
    files = {
        "model_int8.onnx": ("onnx/model_int8.onnx", hashlib.sha256(good).hexdigest()),
        "tokenizer.json": ("tokenizer.json", hashlib.sha256(fresh).hexdigest()),
    }
    monkeypatch.setattr(local_embedding, "_FILES", files)
    stream = Mock(side_effect=lambda *a, **kw: _fake_response(fresh))
    monkeypatch.setattr(local_embedding.httpx, "stream", stream)

    local_embedding.prepare()

    stream.assert_called_once()
    assert stream.call_args.args[1].endswith("tokenizer.json")
    assert (tmp_path / "tokenizer.json").read_bytes() == fresh
