"""채팅 주제 조사(웹 검색·URL 추출) 및 원문용 Markdown 초안 생성 테스트."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.http import Http404
from django.urls import resolve
from rest_framework.test import APIClient

from collector.ingest import research
from collector.ingest.security import FetchedResource
from collector.models import SourceDocument, SourceVersion
from collector.services import start_research_draft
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


@pytest.fixture(autouse=True)
def clear_drafts():
    with research._drafts_lock:
        research._drafts.clear()
    yield
    with research._drafts_lock:
        research._drafts.clear()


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
        ("https://example.org/notes?share=DEMO", ""),
        ("HTTPS://example.org/notes?share=DEMO", ""),
        ("https://example.org/file(1).pdf?share=DEMO", ""),
        ("HTTPS://example.org/file(1).pdf?share=DEMO", ""),
        ("(https://example.org/file(1).pdf?share=DEMO)", ""),
        ("[https://example.org/file[1].pdf?share=DEMO]", ""),
        ("https://example.org/file(1).pdf?share=DEMO.", ""),
        ("(<https://example.org/file(1).pdf?share=DEMO>)!", ""),
        ("(https://example.org/file(1).pdf?share=DEMO) /", ""),
        ("(https://example.org/a(1))(https://example.org/b[2])", ""),
        ("[문서](https://example.org/file(1).pdf?share=DEMO)", "문서"),
        ("https://en.wikipedia.org/wiki/HDFS_(disambiguation) HDFS 정리해줘", "HDFS"),
        ("https://example.org/file[1](a(b)).pdf?share=DEMO HDFS 정리해줘", "HDFS"),
        ("   ", ""),
    ],
)
def test_extract_search_query(raw, expected):
    assert research.extract_search_query(raw) == expected


def test_safe_markdown_filename_strips_unsafe_characters():
    assert research.safe_markdown_filename("HDFS: 분산/파일*시스템?") == "HDFS-분산-파일-시스템.md"
    assert research.safe_markdown_filename("///") == "research-note.md"


def test_url_only_topic_uses_separate_default_title(settings):
    settings.USE_MOCK_LLM = True
    result = research.draft_markdown_source(
        topic="https://example.org/notes?share=DEMO", use_web_search=False
    )
    assert result["title"] == "조사 노트"
    assert "?share=DEMO" not in result["body_md"]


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


@pytest.mark.parametrize("fetch_fails", [False, True])
@pytest.mark.parametrize("scheme", ["https", "HTTPS"])
@pytest.mark.parametrize(
    ("path", "wrapper"),
    [
        ("notes?share=DEMO", "{}"),
        ("file(1).pdf?share=DEMO", "{}"),
        ("file(1).pdf?share=DEMO", "({})"),
        ("file(1).pdf?share=DEMO", "({}) /"),
        ("file(1).pdf?share=DEMO", "{}."),
        ("file[1].pdf?share=DEMO", "[{}]"),
        ("file[1](a(b)).pdf?share=DEMO", "(<{}>)!"),
    ],
)
def test_url_only_input_never_calls_search_apis(fetch_fails, scheme, path, wrapper):
    url = wrapper.format(f"{scheme}://example.org/{path}")
    requests = []

    def fetch(target):
        requests.append(target)
        if fetch_fails:
            raise RuntimeError("offline")
        return FetchedResource(
            url=target,
            content=b"<html><title>Notes</title><p>Shared notes.</p></html>",
            content_type="text/html",
        )

    evidences = research.gather_web_context(url, fetcher=fetch)
    # 수집기는 스킴을 소문자로 정규화한다. 명시한 페이지만 읽고 검색 API는 부르지 않는다.
    assert requests == [f"https://example.org/{path}"]
    assert len(evidences) == (0 if fetch_fails else 1)


@pytest.mark.parametrize(
    ("topic", "expected_url", "expected_query"),
    [
        (
            "[문서](https://example.org/file(1).pdf?share=DEMO)",
            "https://example.org/file(1).pdf?share=DEMO",
            "문서",
        ),
        (
            "https://en.wikipedia.org/wiki/HDFS_(disambiguation) HDFS 정리해줘",
            "https://en.wikipedia.org/wiki/HDFS_(disambiguation)",
            "HDFS",
        ),
    ],
)
def test_url_delimiters_are_shared_by_fetching_and_query_removal(
    monkeypatch, topic, expected_url, expected_query
):
    requests = []
    queries = []

    def fetch(target):
        requests.append(target)
        return FetchedResource(
            url=target,
            content=b"<html><title>Demo</title><p>Shared notes.</p></html>",
            content_type="text/html",
        )

    def search(*args, **kwargs):
        queries.append(args[-1])
        return []

    monkeypatch.setattr(research, "_search_wikipedia", search)
    monkeypatch.setattr(research, "_search_duckduckgo_instant", search)
    monkeypatch.setattr(research, "_search_news_rss", search)

    research.gather_web_context(topic, fetcher=fetch)

    assert requests == [expected_url]
    assert queries == [expected_query] * 4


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


@pytest.mark.parametrize(
    "heading",
    [
        "## 참고 자료",
        "### 참고 자료",
        "## References",
        "### **REFERENCES** ###",
        "## 3. 참고 자료",
        "## 참고 자료 (References)",
        "참고 자료\n---------",
        "참고 자료\n=========",
        "## 3) 참고 링크:",
        "## 3-1. 참고 문헌\uff1a",
        "## [3] 출처",
        "## IV. _Sources_:",
        "## `참고`",
        "## 참고 자료 / References",
        "## 참고 자료 | Reference",
        "## References (참고 자료)",
        "## Source",
        "## 외부 링크",
        "## External Links",
        "## Further Reading",
        "## Bibliography",
        "# 참고 자료",
        "참고\n자료\n---------",
    ],
)
@pytest.mark.parametrize("with_evidence", [False, True])
def test_model_references_are_replaced_by_collected_urls(
    settings, monkeypatch, heading, with_evidence
):
    settings.USE_MOCK_LLM = False
    monkeypatch.setattr(
        research.llm,
        "invoke_structured",
        lambda *_: research.LlmResearchDraft(
            title="Example",
            summary="요약",
            body_md=(
                f"## 개요\n\n설명.\n\n{heading}\n- [Extra](https://example.org/extra)"
                "\n#### 하위 참고\n- https://example.org/also-unverified"
                "\n# 다음 내용\n\n보존할 문단."
            ),
        ),
    )
    evidence = research.WebEvidence("Example", "https://example.org", "Collected.", "url")
    result = research.draft_markdown_source(
        topic="Example",
        web_gatherer=lambda _: [evidence] if with_evidence else [],
    )
    body = result["body_md"]
    assert "/extra" not in body
    assert "also-unverified" not in body
    assert "하위 참고" not in body
    assert "보존할 문단." in body
    assert body.count("https://example.org") == int(with_evidence)
    assert ("## 참고 자료" in body) == with_evidence


def test_reference_titles_cannot_inject_links():
    body = research._append_references(
        "## 개요\n설명.",
        [
            research.WebEvidence(
                "Name](https://unverified.org)\n# fake", "https://example.org", "x", "url"
            )
        ],
    )
    assert "Name\\](https://unverified.org) # fake" in body
    assert body.endswith("](<https://example.org>)")


@pytest.mark.parametrize(
    "heading",
    [
        "## 개요",
        "## 다음 내용",
        "## 참고 사항",
        "## 오픈 소스 개요",
        "## 참고 자료 (작성 방법)",
        "다음 내용\n---------",
        "참고 사항\n=========",
    ],
)
def test_non_reference_headings_are_preserved(heading):
    raw = f"{heading}\n\n보존할 문단.\n\n---\n\n수평선 다음 문단."
    assert research._append_references(raw, []) == raw


@pytest.mark.parametrize(
    ("reference_heading", "next_heading"),
    [
        ("## 참고 자료", "다음 내용\n---------"),
        ("참고 자료\n---------", "다음 내용\n---------"),
        ("참고 자료\n=========", "다음 내용\n========="),
        ("### Sources", "다음 내용\n========="),
    ],
)
def test_setext_heading_closes_reference_section(reference_heading, next_heading):
    raw = (
        f"## 개요\n\n설명.\n\n{reference_heading}\n\n"
        f"- [Extra](https://example.org/extra)\n\n{next_heading}\n\n보존할 문단."
    )
    body = research._append_references(raw, [])
    assert "https://example.org/extra" not in body
    assert "설명." in body
    assert f"{next_heading}\n\n보존할 문단." in body


@pytest.mark.parametrize("fence", ["```", "~~~", "````", "~~~~"])
def test_fenced_code_block_reference_heading_is_preserved(fence):
    code = (
        f"{fence}markdown\n## 참고 자료\n- sample\n참고 자료\n---------\n"
        f"{fence} trailing text\n## Sources\n- still code\n"
        f"{fence[0] * 2}\n## References\n- still code\n{fence}{fence[0]} \t"
    )
    raw = f"## 예시\n\n{code}\n\n## 참고 자료\n- https://fake.test"
    body = research._append_references(
        raw,
        [research.WebEvidence("Official", "https://example.org", "x", "url")],
    )
    assert code.rstrip() in body
    assert "https://fake.test" not in body
    assert "https://example.org" in body


def test_backtick_in_fence_info_does_not_hide_reference_section():
    raw = "## 개요\n\n설명.\n\n```invalid`info\n\n## 참고 자료\n- https://fake.test"
    body = research._append_references(raw, [])
    assert "설명." in body
    assert "https://fake.test" not in body


def test_level_six_reference_heading_is_removed():
    raw = "## 개요\n\n설명.\n\n###### Sources\n- https://fake.test\n## 다음 내용\n\n보존."
    body = research._append_references(raw, [])
    assert "https://fake.test" not in body
    assert "보존." in body


def test_appending_references_is_idempotent():
    evidences = [research.WebEvidence("Example", "https://example.org", "x", "url")]
    body = research._append_references("## 개요\n\n설명.", evidences)
    assert research._append_references(body, evidences) == body


@pytest.mark.parametrize(
    "heading",
    ["## 참고 자료", "## 3. 참고 자료", "참고 자료\n---------", "참고 자료\n========="],
)
@pytest.mark.parametrize("with_evidence", [False, True])
def test_reference_only_draft_fails_before_appending_collected_urls(
    settings, monkeypatch, heading, with_evidence
):
    settings.USE_MOCK_LLM = False
    monkeypatch.setattr(
        research.llm,
        "invoke_structured",
        lambda *_: research.LlmResearchDraft(
            title="Example",
            summary="요약",
            body_md=f"{heading}\n- [Extra](https://example.org/extra)",
        ),
    )
    evidences = [research.WebEvidence("Example", "https://example.org", "x", "url")]
    with pytest.raises(LlmOutputInvalid):
        research.draft_markdown_source(
            topic="Example", web_gatherer=lambda _: evidences if with_evidence else []
        )


def test_oversized_draft_fails_without_truncating_references(settings, monkeypatch):
    settings.USE_MOCK_LLM = False
    monkeypatch.setattr(
        research.llm,
        "invoke_structured",
        lambda *_: research.LlmResearchDraft(
            title="Large", summary="요약", body_md="a" * research.MAX_TEXT_BYTES
        ),
    )
    with pytest.raises(LlmOutputInvalid):
        research.draft_markdown_source(
            topic="Large",
            web_gatherer=lambda _: [
                research.WebEvidence("Example", "https://example.org", "x", "url")
            ],
        )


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
    metadata = job["result_summary"]
    assert metadata["stage"] == "research_draft"
    draft_response = api.get(f"/api/sources/research/{metadata['draft_id']}/")
    assert draft_response.status_code == 200
    summary = draft_response.json()
    assert summary["stage"] == "research_draft"
    assert summary["title"] == "hdfs"
    assert summary["filename"] == "hdfs.md"
    assert "## 개요" in summary["body_md"]
    assert not SourceDocument.objects.exists()
    assert not SourceVersion.objects.exists()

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


@pytest.mark.django_db(transaction=True)
def test_draft_payload_is_private_and_absent_from_job_history(api, settings, monkeypatch):
    owner = get_user_model().objects.create_user(username="owner")
    other = get_user_model().objects.create_user(username="other")
    api.force_authenticate(owner)
    settings.USE_MOCK_LLM = False
    monkeypatch.setattr(
        research.llm,
        "invoke_structured",
        lambda *_: research.LlmResearchDraft(
            title="Private title", summary="Private summary", body_md="Private body ?share=DEMO"
        ),
    )
    response = api.post(
        "/api/sources/research/",
        {"topic": "https://example.org/notes?share=DEMO", "use_web_search": False},
        format="json",
    )
    assert response.status_code == 202
    job = _wait_job(response.json()["job_id"])
    assert job.status == Job.Status.SUCCEEDED
    metadata = job.result_summary
    assert metadata == {
        "stage": "research_draft",
        "draft_id": metadata["draft_id"],
        "web_search_requested": False,
        "web_search_used": False,
        "sources_count": 0,
    }
    for serialized in [
        json.dumps(metadata),
        api.get("/api/jobs/").content.decode(),
        api.get(f"/api/jobs/{job.pk}/").content.decode(),
    ]:
        for secret in ["body_md", "?share=DEMO", "Private", "example.org", '"topic"', '"title"']:
            assert secret not in serialized
    path = f"/api/sources/research/{metadata['draft_id']}/"
    draft = api.get(path)
    assert draft.status_code == 200
    assert draft["Cache-Control"] == "no-store"
    assert draft.json()["body_md"] == "Private body ?share=DEMO"
    assert draft.json()["title"] == "Private title"
    api.force_authenticate(other)
    assert api.get(path).status_code == 404
    settings.DEV_BYPASS_AUTH = False
    assert APIClient().get(path).status_code == 401
    assert not SourceDocument.objects.exists()


@pytest.mark.django_db
def test_active_jobs_are_shared_only_with_the_same_owner():
    # 기본 테스트 트랜잭션은 on_commit 실행을 보류하여 Job을 queued로 유지한다.
    first = start_research_draft(owner_id="1", topic="HDFS")
    repeated = start_research_draft(owner_id="1", topic="HDFS")
    other = start_research_draft(owner_id="2", topic="HDFS")
    assert first.pk == repeated.pk
    assert other.pk != first.pk
    assert other.input_hash != first.input_hash


def test_drafts_expire_and_oldest_is_evicted(settings, monkeypatch):
    settings.USE_MOCK_LLM = True
    monkeypatch.setattr(research, "MAX_DRAFTS", 2)
    now = 100.0
    monkeypatch.setattr(research, "time", SimpleNamespace(monotonic=lambda: now))

    def create():
        return research.create_research_draft(owner_id="1", topic="HDFS", use_web_search=False)[
            "draft_id"
        ]

    first, second, third = create(), create(), create()
    with pytest.raises(Http404):
        research.get_research_draft(draft_id=first, owner_id="1")
    assert research.get_research_draft(draft_id=second, owner_id="1")["title"] == "HDFS"
    with pytest.raises(Http404):
        research.get_research_draft(draft_id=third, owner_id="2")
    with pytest.raises(Http404):
        research.get_research_draft(draft_id=str(uuid4()), owner_id="1")
    now += research.DRAFT_TTL_SECONDS
    with pytest.raises(Http404):
        research.get_research_draft(draft_id=third, owner_id="1")
    assert not research._drafts


@pytest.mark.django_db
def test_draft_api_returns_same_404_for_missing_and_expired(api, monkeypatch):
    owner = get_user_model().objects.create_user(username="expired-owner")
    api.force_authenticate(owner)
    now = 100.0
    monkeypatch.setattr(research, "time", SimpleNamespace(monotonic=lambda: now))
    metadata = research.create_research_draft(
        owner_id=str(owner.pk), topic="HDFS", use_web_search=False
    )
    path = f"/api/sources/research/{metadata['draft_id']}/"
    assert api.get(path).status_code == 200
    now += research.DRAFT_TTL_SECONDS
    expired = api.get(path)
    missing = api.get(f"/api/sources/research/{uuid4()}/")
    assert expired.status_code == missing.status_code == 404
    assert expired.json() == missing.json()
