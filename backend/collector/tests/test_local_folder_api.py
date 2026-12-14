"""로컬 폴더 수집 HTTP 완료 기준 6·7·11·13·14·15 (Run 01 local-markdown-ingest)."""

from __future__ import annotations

import json
import logging
import os

import pytest
from rest_framework.test import APIClient

from collector.models import SourceChunk, SourceDocument, SourceVersion
from collector.tests.test_storage_and_api import _wait_job
from wiki.models import Job

FOLDER_ID = "inbox"
ROOT_NAME = "vault-zz91"
REJECTED = {
    "error_code": "INVALID_SOURCE_INPUT",
    "message": "등록되지 않은 로컬 폴더입니다.",
    "detail": {},
}
CHUNK_KEYS = {
    "id",
    "source_version_id",
    "version_collected_at",
    "locator",
    "body_text",
    "ordinal",
    "document",
    "version_no",
}


@pytest.fixture
def root(settings, tmp_path):
    path = tmp_path / ROOT_NAME
    path.mkdir()
    settings.LOCAL_SOURCE_ROOTS = {FOLDER_ID: str(path)}
    settings.LOCAL_SOURCE_MAX_FILES = 100
    settings.LOCAL_SOURCE_MAX_TOTAL_BYTES = 20 * 1024 * 1024
    settings.DEV_BYPASS_AUTH = True
    settings.USE_MOCK_LLM = True
    return path


def _assert_no_path(text, root):
    for leaked in (str(root), os.path.realpath(root), ROOT_NAME):
        assert leaked not in text


def _import(client):
    res = client.post("/api/sources/local/", {"folder_id": FOLDER_ID}, format="json")
    assert res.status_code == 202
    body = res.json()
    assert set(body) == {"job_id", "job_type", "status"}
    assert body["job_type"] == "collect"
    job = _wait_job(body["job_id"])
    assert job.status == Job.Status.SUCCEEDED
    return res, client.get(f"/api/jobs/{body['job_id']}/")


@pytest.mark.django_db
def test_6_disabled_lists_nothing_and_rejects_import(settings):
    """완료 기준 6: 허용 루트가 비어 있으면 목록은 빈 목록, 가져오기는 400이다."""
    settings.LOCAL_SOURCE_ROOTS = {}
    settings.DEV_BYPASS_AUTH = True
    client = APIClient()

    listed = client.get("/api/sources/local-folders/")
    assert listed.status_code == 200
    assert listed.json() == {"results": []}

    res = client.post("/api/sources/local/", {"folder_id": FOLDER_ID}, format="json")
    assert res.status_code == 400
    assert res.json() == REJECTED
    assert not Job.objects.exists()


@pytest.mark.django_db
def test_6_folder_list_shows_ids_in_order_without_paths(settings, tmp_path):
    """완료 기준 6·11: 목록은 설정 순서의 ID와 이름만 싣고 절대 경로를 싣지 않는다."""
    settings.LOCAL_SOURCE_ROOTS = {
        "inbox": str(tmp_path / ROOT_NAME),
        "archive": str(tmp_path / "other-root"),
    }
    settings.DEV_BYPASS_AUTH = True

    res = APIClient().get("/api/sources/local-folders/")

    assert res.status_code == 200
    assert res.json() == {
        "results": [{"id": "inbox", "name": "inbox"}, {"id": "archive", "name": "archive"}]
    }
    _assert_no_path(res.content.decode(), tmp_path / ROOT_NAME)
    assert str(tmp_path) not in res.content.decode()


@pytest.mark.django_db
def test_local_folder_endpoints_require_authentication(root, settings):
    """새 엔드포인트도 기존 인증을 요구한다(위협 모델: 위장)."""
    settings.DEV_BYPASS_AUTH = False
    client = APIClient()

    listed = client.get("/api/sources/local-folders/")
    imported = client.post("/api/sources/local/", {"folder_id": FOLDER_ID}, format="json")

    for res in (listed, imported):
        assert res.status_code == 401
        assert res.json()["error_code"] == "UNAUTHORIZED"
    assert not Job.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_7_import_returns_202_and_sources_list_shows_local_files(root, caplog):
    """완료 기준 7·11·13: 202 + Job 성공, 원문 목록에 local_file 두 개, 경로 미노출."""
    caplog.set_level(logging.DEBUG)
    (root / "a.md").write_text("ALPHA_API_BODY 첫 파일", encoding="utf-8")
    (root / "notes").mkdir()
    (root / "notes" / "b.md").write_text("BETA_API_BODY 둘째 파일", encoding="utf-8")
    client = APIClient()

    accepted, poll = _import(client)

    assert poll.status_code == 200
    summary = poll.json()["result_summary"]
    counts = summary["counts"]
    assert counts["created"] == 2 and counts["scanned"] == 2
    assert counts["scanned"] == sum(v for k, v in counts.items() if k != "scanned")
    assert summary["documents_collected"] == 2
    assert not Job.objects.filter(job_type=Job.JobType.COMPILE).exists()

    sources = client.get("/api/sources/")
    assert sources.status_code == 200
    local = [s for s in sources.json()["results"] if s["source_type"] == "local_file"]
    assert sorted(s["title"] for s in local) == ["a.md", "notes/b.md"]
    assert all(s["original_url"] is None and s["latest_version_no"] == 1 for s in local)
    assert sorted(s["id"] for s in local) == sorted(summary["source_document_ids"])

    for text in (accepted.content.decode(), poll.content.decode(), caplog.text):
        _assert_no_path(text, root)
        assert "ALPHA_API_BODY" not in text and "BETA_API_BODY" not in text
    _assert_no_path(sources.content.decode(), root)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "folder_id",
    ["../etc", "/etc/passwd", "inbox/../x", "nope", "Inbox", "inbox/"],
)
def test_11_unregistered_or_path_folder_id_is_rejected(root, folder_id):
    """완료 기준 11: 등록되지 않은 ID·경로 문자열은 400이고 입력을 되싣지 않는다."""
    res = APIClient().post("/api/sources/local/", {"folder_id": folder_id}, format="json")

    assert res.status_code == 400
    assert res.json() == REJECTED
    assert not Job.objects.exists()


@pytest.mark.django_db
def test_11_absolute_root_path_as_folder_id_is_rejected_without_echo(root):
    """완료 기준 11: 허용 루트의 절대 경로를 보내도 400이고 그 경로를 응답에 싣지 않는다.

    경로가 64자를 넘으면 DRF 검증 오류가 먼저 나므로 오류 코드는 묻지 않는다.
    """
    res = APIClient().post("/api/sources/local/", {"folder_id": str(root)}, format="json")

    assert res.status_code == 400
    _assert_no_path(res.content.decode(), root)
    assert not Job.objects.exists()


@pytest.mark.django_db
def test_11_registered_root_path_as_folder_id_is_rejected(settings):
    """완료 기준 11: 등록된 루트의 짧은 절대 경로를 ID 자리에 보내도 INVALID_SOURCE_INPUT."""
    settings.LOCAL_SOURCE_ROOTS = {FOLDER_ID: "/data/wikify/inbox"}
    settings.DEV_BYPASS_AUTH = True

    res = APIClient().post(
        "/api/sources/local/", {"folder_id": "/data/wikify/inbox"}, format="json"
    )

    assert res.status_code == 400
    assert res.json() == REJECTED
    assert not Job.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("payload", [{}, {"folder_id": "a" * 65}])
def test_11_missing_or_too_long_folder_id_is_validation_error(root, payload):
    """`folder_id`가 없거나 64자를 넘으면 DRF 검증 오류 400이다."""
    res = APIClient().post("/api/sources/local/", payload, format="json")

    assert res.status_code == 400
    assert set(res.json()) == {"error_code", "message", "detail"}
    assert res.json()["error_code"] == "INVALID"
    assert "a" * 65 not in res.content.decode()
    assert not Job.objects.exists()


def _orm_source(source_type, external_id, title, body, version_no=1, document=None):
    """수집 엔진 없이 원문 문서·버전·청크 하나를 만든다(Task 6이 Task 5 없이 확인)."""
    document = document or SourceDocument.objects.create(
        source_type=source_type, external_id=external_id, title=title
    )
    version = SourceVersion.objects.create(
        document=document,
        version_no=version_no,
        content_hash=f"{external_id}-{version_no}".ljust(64, "0")[:64],
        body_md=body,
    )
    chunk = SourceChunk.objects.create(
        source_version=version, locator="p1", body_text=body, ordinal=1
    )
    return document, chunk


@pytest.mark.django_db
def test_14_chunk_api_adds_version_no_for_every_source_type(settings):
    """완료 기준 14: 청크 응답 최상위에 version_no가 더해지고 기존 필드는 그대로다."""
    settings.DEV_BYPASS_AUTH = True
    text_doc, _ = _orm_source("text", "text:t1", "텍스트", "텍스트 v1")
    _, text_v2 = _orm_source("text", "text:t1", "텍스트", "텍스트 v2", 2, text_doc)
    _, local_chunk = _orm_source("local_file", "local:" + "0" * 64, "a.md", "로컬 본문")
    client = APIClient()

    text_res = client.get(f"/api/chunks/{text_v2.id}/")
    local_res = client.get(f"/api/chunks/{local_chunk.id}/")

    assert text_res.status_code == 200 and local_res.status_code == 200
    text_body, local_body = text_res.json(), local_res.json()
    assert set(text_body) == set(local_body) == CHUNK_KEYS
    assert text_body["version_no"] == 2
    assert local_body["version_no"] == 1
    assert local_body["document"]["source_type"] == "local_file"
    assert local_body["document"]["original_url"] is None
    assert local_body["document"]["title"] == "a.md"


@pytest.mark.django_db(transaction=True)
def test_15_chunk_keeps_collected_content_after_v2_import(root):
    """완료 기준 15(pytest 부분): v2를 가져와도 v1 청크는 v1 본문과 version_no=1을 돌려준다."""
    path = root / "a.md"
    path.write_text("첫 수집 문단 V1_ONLY", encoding="utf-8")
    client = APIClient()
    _import(client)
    v1_chunk = SourceChunk.objects.get(source_version__document__title="a.md")

    path.write_text("고친 문단 V2_ONLY", encoding="utf-8")
    _, poll = _import(client)
    assert poll.json()["result_summary"]["counts"]["updated"] == 1
    v2_chunk = SourceChunk.objects.get(source_version__version_no=2)

    old = client.get(f"/api/chunks/{v1_chunk.id}/").json()
    new = client.get(f"/api/chunks/{v2_chunk.id}/").json()

    assert (old["version_no"], old["body_text"]) == (1, "첫 수집 문단 V1_ONLY")
    assert (new["version_no"], new["body_text"]) == (2, "고친 문단 V2_ONLY")
    assert old["document"]["id"] == new["document"]["id"]
    assert old["document"]["original_url"] is None
    for res in (old, new):
        _assert_no_path(json.dumps(res, ensure_ascii=False), root)
