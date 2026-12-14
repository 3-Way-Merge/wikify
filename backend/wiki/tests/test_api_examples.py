import json
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
API_EXAMPLES = ROOT / "docs" / "contracts" / "api_examples.json"

# docs/SPEC.md §7, GET/POST로 묶인 행은 메서드별로 나눴다
EXPECTED_ENDPOINTS = [
    "POST /api/auth/google/",
    "POST /api/sources/notion/",
    "POST /api/sources/upload/",
    "GET /api/sources/",
    "GET /api/sources/local-folders/",
    "POST /api/sources/local/",
    "GET /api/chunks/{chunk_id}/",
    "GET /api/topics/",
    "POST /api/topics/",
    "DELETE /api/topics/{topic_id}/",
    "POST /api/internal/topics/collect/",
    "GET /api/schemas/",
    "POST /api/schemas/",
    "POST /api/schemas/chat/",
    "POST /api/wiki/compile/",
    "GET /api/jobs/{job_id}/",
    "GET /api/llm-settings/",
    "PATCH /api/llm-settings/",
    "POST /api/llm-settings/providers/",
    "DELETE /api/llm-settings/providers/{provider}/",
    "GET /api/wiki/pages/",
    "GET /api/wiki/pages/{page_id}/",
    "PUT /api/wiki/pages/{page_id}/",
    "GET /api/wiki/pages/{page_id}/versions/",
    "POST /api/wiki/pages/{page_id}/rollback/",
    "POST /api/wiki/pages/{page_id}/compact/",
    "GET /api/proposals/",
    "POST /api/proposals/{proposal_id}/decision/",
    "GET /api/briefing/latest/",
    "POST /api/internal/dreaming/run/",
    "POST /api/chat/",
    "GET /api/chat/logs/",
]

SNAKE_CASE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
# 앞에 영숫자·하이픈·밑줄이 없는 ntn_/sk- 토큰만 본다 ("task-..." 같은 단어를 빼기 위함)
SECRET_LIKE = re.compile(r"(?<![A-Za-z0-9_-])(?:ntn_|sk-)[A-Za-z0-9_-]*")
# docs/SPEC.md §8.1: [[slug]] 또는 [[slug|표시제목]]
VALID_LINK = re.compile(r"\[\[([a-z0-9]+(?:-[a-z0-9]+)*)(?:\|[^\[\]|\n]+)?\]\]")
ACCEPTED_LINK_TEXTS = ["[[rag]]", "[[hybrid-search|하이브리드 검색]]", "링크가 없는 문장"]
REJECTED_LINK_TEXTS = [
    "[[rag|RAG]] 와 [[|bad]]",
    "[[]]",
    "[[제목]]",
    "[[RAG (검색 증강 생성)]]",
    "[[rag|]]",
    "[[RAG\n검색]]",
    "[[rag]] 와 [[bad|\n]]",
    "[[rag",
    "[[-rag]]",
    "[[rag-]]",
    "[[rag--search]]",
]


def _load():
    return json.loads(API_EXAMPLES.read_text(encoding="utf-8"))


def _examples(data):
    for endpoint, spec in data.items():
        for example in spec["examples"]:
            yield endpoint, example


def _object_keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _object_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _object_keys(child)


def _string_values(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _string_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from _string_values(child)


def _links_are_valid(text):
    # 유효한 링크를 모두 지운 뒤 남은 "[[" 는 잘못된 링크다
    return "[[" not in VALID_LINK.sub("", text)


@pytest.mark.parametrize("text", ACCEPTED_LINK_TEXTS)
def test_link_check_accepts_slug_links(text):
    assert _links_are_valid(text)


@pytest.mark.parametrize("text", REJECTED_LINK_TEXTS)
def test_link_check_rejects_malformed_links(text):
    assert not _links_are_valid(text)


def test_api_examples_has_exactly_spec_endpoints():
    assert len(EXPECTED_ENDPOINTS) == 32
    assert sorted(_load()) == sorted(EXPECTED_ENDPOINTS)


def test_api_examples_nested_object_keys_are_snake_case():
    data = _load()
    bad = {
        f"{endpoint}: {key}"
        for endpoint, spec in data.items()
        for key in _object_keys(spec)
        if not SNAKE_CASE.match(key)
    }
    assert not bad


def test_api_examples_every_example_has_name_request_status_body():
    data = _load()
    for endpoint, spec in data.items():
        assert spec["examples"], endpoint
    for endpoint, example in _examples(data):
        assert {"name", "request", "status", "body"} <= set(example), endpoint
        assert isinstance(example["status"], int), endpoint


def test_api_examples_error_status_uses_error_body():
    for endpoint, example in _examples(_load()):
        if example["status"] >= 400:
            assert set(example["body"]) == {"error_code", "message", "detail"}, (
                endpoint,
                example["name"],
            )


def test_api_examples_accepted_status_uses_job_body():
    for endpoint, example in _examples(_load()):
        if example["status"] == 202:
            assert set(example["body"]) == {"job_id", "job_type", "status"}, (
                endpoint,
                example["name"],
            )


def test_api_examples_upload_has_multipart_pdf_example():
    examples = _load()["POST /api/sources/upload/"]["examples"]
    multipart = [e for e in examples if e.get("content_type") == "multipart/form-data"]
    assert multipart
    for example in multipart:
        assert set(example["request"]) == {"source_type", "title", "file"}, example["name"]
    assert any(e["request"]["source_type"] == "pdf" for e in multipart)


def test_api_examples_contain_no_secret_like_strings():
    text = API_EXAMPLES.read_text(encoding="utf-8")
    assert [token for token in SECRET_LIKE.findall(text) if len(token) >= 20] == []


def test_api_examples_wiki_links_use_slug_format():
    bad = [text for text in _string_values(_load()) if not _links_are_valid(text)]
    assert bad == []


def test_api_examples_wiki_page_detail_version_has_metadata_json_object():
    examples = _load()["GET /api/wiki/pages/{page_id}/"]["examples"]
    ok = [e for e in examples if e["status"] == 200]
    assert ok
    for example in ok:
        version = example["body"]["version"]
        assert isinstance(version.get("metadata_json"), dict), example["name"]


def test_api_examples_wiki_page_update_conflict_detail_has_latest_version():
    examples = _load()["PUT /api/wiki/pages/{page_id}/"]["examples"]
    conflicts = [e for e in examples if e["status"] == 409]
    assert conflicts
    for example in conflicts:
        detail = example["body"]["detail"]
        assert set(detail) == {"current_version_no", "latest_version_id", "latest_body_md"}
        assert type(detail["current_version_no"]) is int, example["name"]
        assert isinstance(detail["latest_version_id"], str), example["name"]
        assert isinstance(detail["latest_body_md"], str), example["name"]
