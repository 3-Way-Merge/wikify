"""채팅 주제 조사(웹 검색·URL 추출) 및 원문용 Markdown 초안 생성 테스트."""

from __future__ import annotations

import json
import time

import pytest
from django.urls import resolve
from rest_framework.test import APIClient

from collector.ingest import research
from collector.ingest.security import FetchedResource
from collector.models import SourceDocument, SourceVersion
from collector.views import ResearchDraftView
from config.exceptions import ServiceUnavailable
from wiki.errors import LlmOutputInvalid
from wiki.models import Job, WikiPage, WikiSchema


def _wait_job(job_id: str) -> Job:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        job = Job.objects.get(pk=job_id)
        if job.status in (Job.Status.SUCCEEDED, Job.Status.FAILED):
            return job
        time.sleep(0.05)
    pytest.fail(f"Job {job_id}이 5초 안에 끝나지 않았습니다.")


@pytest.fixture
def api(settings):
    settings.DEV_BYPASS_AUTH = True
    settings.USE_MOCK_LLM = True
    settings.SEARCH_BACKEND = "db"
    return APIClient()


def test_research_route_is_registered():
    assert resolve("/api/sources/research/").func.view_class is ResearchDraftView


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("hdfs에 대해서 정리해줘", "hdfs"),
        ("HDFS에 대해서 md 파일로 정리해줘", "HDFS"),
        ("HDFS 정리해서 마크다운으로 만들어줘", "HDFS"),
        ("HDFS 아키텍처와 동작 원리를 자세히 정리해 주세요!", "HDFS 아키텍처와 동작 원리"),
        ("아파치 카프카가 뭐야?", "아파치 카프카"),
        ("Explain HDFS architecture", "HDFS architecture"),
        ("https://hadoop.apache.org/docs/ HDFS 정리해줘", "HDFS"),
        ("   ", ""),
    ],
)
def test_extract_search_query(raw, expected):
    assert research.extract_search_query(raw) == expected


def test_safe_markdown_filename_strips_unsafe_characters():
    assert research.safe_markdown_filename("HDFS: 분산/파일*시스템?") == "HDFS-분산-파일-시스템.md"
    assert research.safe_markdown_filename("///") == "research-note.md"


def test_gather_web_context_collects_explicit_url_and_wikipedia():
    def fake_fetch(url: str) -> FetchedResource:
        if url == "https://hadoop.apache.org/hdfs":
            html = (
                b"<html><head><title>HDFS Guide</title></head>"
                b"<body><p>HDFS stores large files across clusters.</p></body></html>"
            )
            return FetchedResource(url=url, content=html, content_type="text/html; charset=utf-8")
        if "ko.wikipedia.org" in url and "list=search" in url:
            payload = {"query": {"search": [{"pageid": 101}]}}
            return FetchedResource(
                url=url,
                content=json.dumps(payload).encode(),
                content_type="application/json",
            )
        if "ko.wikipedia.org" in url and "pageids=101" in url:
            payload = {
                "query": {
                    "pages": {
                        "101": {
                            "title": "아파치 하둡",
                            "fullurl": "https://ko.wikipedia.org/wiki/Apache_Hadoop",
                            "extract": (
                                "하둡 분산 파일 시스템(HDFS)은 대용량 데이터를 분산 저장한다."
                            ),
                        }
                    }
                }
            }
            return FetchedResource(
                url=url,
                content=json.dumps(payload).encode(),
                content_type="application/json",
            )
        if "en.wikipedia.org" in url and "list=search" in url:
            payload = {"query": {"search": [{"pageid": 202}]}}
            return FetchedResource(
                url=url,
                content=json.dumps(payload).encode(),
                content_type="application/json",
            )
        if "en.wikipedia.org" in url and "pageids=202" in url:
            payload = {
                "query": {
                    "pages": {
                        "202": {
                            "title": "Apache Hadoop",
                            "fullurl": "https://en.wikipedia.org/wiki/Apache_Hadoop",
                            "extract": (
                                "HDFS splits files into large blocks and replicates them "
                                "across DataNodes."
                            ),
                        }
                    }
                }
            }
            return FetchedResource(
                url=url,
                content=json.dumps(payload).encode(),
                content_type="application/json",
            )
        raise AssertionError(f"unexpected url: {url}")

    evidences = research.gather_web_context(
        "https://hadoop.apache.org/hdfs HDFS에 대해서 정리해줘",
        fetcher=fake_fetch,
    )

    assert [e.provider for e in evidences] == ["url", "wikipedia", "wikipedia"]
    assert evidences[0].title == "HDFS Guide"
    assert "DataNodes" in evidences[2].excerpt


def test_gather_web_context_falls_back_to_duckduckgo_and_news_when_wikipedia_empty():
    rss = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>News</title>
    <item>
      <title>New Tech Briefing</title>
      <link>https://news.example.com/item-1</link>
      <description>Detailed overview of the new distributed engine.</description>
    </item>
    </channel></rss>"""

    def fake_fetch(url: str) -> FetchedResource:
        if "wikipedia.org" in url:
            return FetchedResource(
                url=url,
                content=json.dumps({"query": {"search": []}}).encode(),
                content_type="application/json",
            )
        if "api.duckduckgo.com" in url:
            payload = {
                "Heading": "DuckDuckGo Entry",
                "AbstractText": "Official summary from DuckDuckGo instant answers.",
                "AbstractURL": "https://docs.example.com/entry",
            }
            return FetchedResource(
                url=url,
                content=json.dumps(payload).encode(),
                content_type="application/json",
            )
        if "news.google.com" in url:
            return FetchedResource(url=url, content=rss, content_type="application/rss+xml")
        raise AssertionError(f"unexpected url: {url}")

    evidences = research.gather_web_context("신규 기술 정리해줘", fetcher=fake_fetch)

    assert [e.provider for e in evidences] == ["duckduckgo", "news"]
    assert evidences[0].url == "https://docs.example.com/entry"
    assert evidences[1].url == "https://news.example.com/item-1"


def test_gather_web_context_skips_wikipedia_disambiguation_pages():
    def fake_fetch(url: str) -> FetchedResource:
        if "ko.wikipedia.org" in url:
            return FetchedResource(
                url=url,
                content=json.dumps({"query": {"search": []}}).encode(),
                content_type="application/json",
            )
        if "en.wikipedia.org" in url and "list=search" in url:
            payload = {"query": {"search": [{"pageid": 1}, {"pageid": 2}]}}
            return FetchedResource(
                url=url,
                content=json.dumps(payload).encode(),
                content_type="application/json",
            )
        if "en.wikipedia.org" in url and "pageids=" in url:
            payload = {
                "query": {
                    "pages": {
                        "1": {
                            "title": "HDF",
                            "fullurl": "https://en.wikipedia.org/wiki/HDF",
                            "extract": "HDF may refer to:",
                            "pageprops": {"disambiguation": ""},
                        },
                        "2": {
                            "title": "Apache Hadoop",
                            "fullurl": "https://en.wikipedia.org/wiki/Apache_Hadoop",
                            "extract": "Apache Hadoop includes HDFS for distributed storage.",
                        },
                    }
                }
            }
            return FetchedResource(
                url=url,
                content=json.dumps(payload).encode(),
                content_type="application/json",
            )
        return FetchedResource(url=url, content=b"{}", content_type="application/json")

    evidences = research.gather_web_context("hdfs 정리해줘", fetcher=fake_fetch)

    assert len(evidences) == 1
    assert evidences[0].title == "Apache Hadoop (Wikipedia)"


def test_gather_web_context_ignores_individual_network_failures():
    def always_fail(_url: str) -> FetchedResource:
        raise RuntimeError("offline")

    assert research.gather_web_context("HDFS 정리해줘", fetcher=always_fail) == []


def test_draft_markdown_source_uses_web_context_and_appends_verified_references(
    settings, monkeypatch
):
    settings.USE_MOCK_LLM = False
    captured = {}

    def fake_invoke(messages, schema):
        captured["messages"] = messages
        captured["schema"] = schema
        return research.LlmResearchDraft(
            title="HDFS (Hadoop Distributed File System)",
            summary="HDFS의 NameNode와 DataNode 기반 분산 저장 구조를 정리했습니다.",
            body_md="## 개요\n\nHDFS는 대용량 파일을 블록 단위로 나누어 여러 노드에 분산 저장한다.",
        )

    monkeypatch.setattr(research.llm, "invoke_structured", fake_invoke)
    evidences = [
        research.WebEvidence(
            title="Apache Hadoop (Wikipedia)",
            url="https://en.wikipedia.org/wiki/Apache_Hadoop",
            excerpt="HDFS stores files as sequences of blocks across DataNodes.",
            provider="wikipedia",
        )
    ]

    result = research.draft_markdown_source(
        topic="hdfs에 대해서 정리해줘",
        use_web_search=True,
        web_gatherer=lambda _topic: evidences,
    )

    assert captured["schema"] is research.LlmResearchDraft
    assert "<web_source" in captured["messages"][1][1]
    assert result["stage"] == "research_draft"
    assert result["title"] == "HDFS (Hadoop Distributed File System)"
    assert result["filename"] == "HDFS-(Hadoop-Distributed-File-System).md"
    assert result["web_search_requested"] is True
    assert result["web_search_used"] is True
    assert "## 참고 자료" in result["body_md"]
    assert "https://en.wikipedia.org/wiki/Apache_Hadoop" in result["body_md"]
    assert result["sources"] == [
        {
            "title": "Apache Hadoop (Wikipedia)",
            "url": "https://en.wikipedia.org/wiki/Apache_Hadoop",
            "provider": "wikipedia",
        }
    ]


def test_draft_markdown_source_retries_once_on_invalid_llm_output(settings, monkeypatch):
    settings.USE_MOCK_LLM = False
    attempts = 0

    def flaky_invoke(_messages, _schema):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise LlmOutputInvalid()
        return research.LlmResearchDraft(
            title="HDFS",
            summary="HDFS 개요입니다.",
            body_md="## 개요\n\nHDFS는 대용량 분산 파일 시스템이다.",
        )

    monkeypatch.setattr(research.llm, "invoke_structured", flaky_invoke)

    result = research.draft_markdown_source(topic="HDFS 정리해줘", use_web_search=False)

    assert attempts == 2
    assert result["web_search_requested"] is False
    assert result["web_search_used"] is False


@pytest.mark.django_db(transaction=True)
def test_research_api_creates_draft_job_saves_source_and_compiles(api):
    res = api.post(
        "/api/sources/research/",
        {"topic": "hdfs에 대해서 정리해줘", "use_web_search": True},
        format="json",
    )

    assert res.status_code == 202
    payload = res.json()
    assert payload["job_type"] == "collect"

    _wait_job(payload["job_id"])
    job = api.get(f"/api/jobs/{payload['job_id']}/").json()
    assert job["status"] == "succeeded"
    summary = job["result_summary"]
    assert summary["stage"] == "research_draft"
    assert summary["title"] == "hdfs"
    assert summary["filename"] == "hdfs.md"
    assert "## 개요" in summary["body_md"]

    # 생성된 초안을 기존 텍스트 원문 업로드 API로 바로 원문 등록할 수 있어야 한다
    upload = api.post(
        "/api/sources/upload/",
        {
            "source_type": "text",
            "title": summary["title"],
            "text": summary["body_md"],
        },
        format="json",
    )
    assert upload.status_code == 202
    _wait_job(upload.json()["job_id"])
    upload_job = api.get(f"/api/jobs/{upload.json()['job_id']}/").json()
    assert upload_job["status"] == "succeeded"
    doc = SourceDocument.objects.get(title="hdfs", source_type="text")
    assert SourceVersion.objects.filter(document=doc).count() == 1

    # 등록한 원문이 기존 컴파일·출처 검증 파이프라인을 그대로 통과하는지 확인한다
    schema, _ = WikiSchema.objects.get_or_create(
        name="개념 위키",
        mode=WikiSchema.Mode.PRESET,
        revision=1,
        defaults={
            "rules_json": {
                "classification_criteria": "개념 단위로 정리한다.",
                "categories": [],
                "sections": ["개요", "핵심 개념"],
                "preserve_questions": False,
            }
        },
    )
    compiled = api.post(
        "/api/wiki/compile/",
        {"source_document_ids": [str(doc.id)], "schema_id": str(schema.id)},
        format="json",
    )
    assert compiled.status_code == 202
    compile_job = _wait_job(compiled.json()["job_id"])
    assert compile_job.status == Job.Status.SUCCEEDED
    assert WikiPage.objects.filter(title="hdfs").exists()


@pytest.mark.django_db
@pytest.mark.parametrize("body", [{}, {"topic": ""}, {"topic": "   "}, {"topic": "a" * 501}])
def test_research_api_rejects_invalid_input(api, body):
    res = api.post("/api/sources/research/", body, format="json")
    assert res.status_code == 400
    assert res.json()["error_code"] == "INVALID"
    assert not Job.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_research_api_records_failed_job_on_llm_outage(api, settings, monkeypatch):
    settings.USE_MOCK_LLM = False
    monkeypatch.setattr(research, "gather_web_context", lambda _topic: [])

    def fail(_messages, _schema):
        raise ServiceUnavailable()

    monkeypatch.setattr(research.llm, "invoke_structured", fail)

    res = api.post(
        "/api/sources/research/",
        {"topic": "HDFS 정리해줘", "use_web_search": True},
        format="json",
    )
    assert res.status_code == 202
    _wait_job(res.json()["job_id"])
    job = api.get(f"/api/jobs/{res.json()['job_id']}/").json()
    assert job["status"] == "failed"
    assert job["error_message"].startswith("SERVICE_UNAVAILABLE:")
