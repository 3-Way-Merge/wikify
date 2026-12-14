"""완료 기준 13의 Dreaming 부분: 예약 Dreaming은 local_file 원문을 고르지 않는다.

수집 엔진 없이 ORM으로 문서·버전·청크를 만든다(DB 열은 source_type 선택지를 강제하지 않는다).
같은 조건의 text 원문은 지금처럼 골라지는지 한 테스트 안에서 함께 본다.
"""

import hashlib
import pathlib
import re

import pytest
from django.core.management import call_command

from collector.models import SourceChunk, SourceDocument, SourceVersion
from wiki import llm
from wiki.compiler.output import LlmDreamingResult
from wiki.compiler.service import compile_sources
from wiki.models import WikiCitation
from wiki.services import run_dreaming, select_sources

SOURCES = pathlib.Path(__file__).resolve().parents[2] / "seeds" / "sources"
SCHEMA_ID = "00000005-0000-4000-8000-000000000001"
NOT_RELEVANT = LlmDreamingResult(relevant=False, updates=[], new_pages=[])


@pytest.fixture
def demo(db):
    call_command("loaddata", "demo", verbosity=0)


@pytest.fixture
def llm_messages(monkeypatch):
    """실제 LLM 경로에서 Dreaming이 LLM에 보낸 메시지를 기록한다. 응답은 '무관'."""
    sent = []

    def invoke(messages, schema):
        sent.append("\n".join(text for _, text in messages))
        return NOT_RELEVANT

    monkeypatch.setattr(llm, "invoke_structured", invoke)
    return sent


def _add(source_type, name, text, document=None, version_no=1):
    """시드 원문처럼 문단 단위 청크로 원문 버전을 만든다."""
    title = text.splitlines()[0].lstrip("# ")
    document = document or SourceDocument.objects.create(
        source_type=source_type, external_id=f"{source_type}:{name}", title=title
    )
    version = SourceVersion.objects.create(
        document=document,
        version_no=version_no,
        content_hash=hashlib.sha256(text.encode()).hexdigest(),
        body_md=text,
    )
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    for i, paragraph in enumerate(paragraphs, 1):
        SourceChunk.objects.create(
            source_version=version, locator=f"p{i}", body_text=paragraph, ordinal=i
        )
    return version


def _seed(name):
    return (SOURCES / name).read_text(encoding="utf-8")


def _assert_skipped(summary, version):
    assert str(version.id) not in summary["source_version_ids"]
    assert str(version.id) not in summary["failed_source_version_ids"]


def test_13_uncompiled_local_document_is_not_selected_by_dreaming(demo, llm_messages, settings):
    """완료 기준 13: 컴파일한 적 없는 local_file 원문은 고르지 않고, 같은 text 원문은 고른다."""
    local = _add("local_file", "rrf.md", _seed("03-reinforce-hybrid-rrf.md") + "\n\nLOCAL_ONLY_V1")
    text = _add("text", "chunk.md", _seed("04-conflict-chunk-size.md"))

    assert [v.id for v in select_sources()] == [text.id]

    settings.USE_MOCK_LLM = False  # 컴파일은 Mock, Dreaming은 기록하는 가짜 LLM으로
    summary = run_dreaming()

    assert summary["source_version_ids"] == [str(text.id)]
    _assert_skipped(summary, local)
    assert len(llm_messages) == 1
    assert all("LOCAL_ONLY_V1" not in message for message in llm_messages)


def test_13_compiled_local_document_v2_is_not_selected_by_dreaming(demo, llm_messages, settings):
    """완료 기준 13: 컴파일해 인용이 생긴 뒤의 local_file v2도 고르지 않는다. text v2는 고른다."""
    local_text = _seed("03-reinforce-hybrid-rrf.md")
    plain_text = _seed("04-conflict-chunk-size.md")
    local_v1 = _add("local_file", "rrf.md", local_text)
    text_v1 = _add("text", "chunk.md", plain_text)
    compile_sources([str(local_v1.document_id), str(text_v1.document_id)], SCHEMA_ID)
    # 전제: 두 원문 모두 컴파일돼 v1 청크가 위키에 인용됐다
    assert WikiCitation.objects.filter(source_chunk__source_version=local_v1).exists()
    assert WikiCitation.objects.filter(source_chunk__source_version=text_v1).exists()

    local_v2 = _add(
        "local_file", "rrf.md", local_text + "\n\nLOCAL_ONLY_V2 새 문단.", local_v1.document, 2
    )
    text_v2 = _add("text", "chunk.md", plain_text + "\n\n텍스트 v2 새 문단.", text_v1.document, 2)

    assert [v.id for v in select_sources()] == [text_v2.id]

    settings.USE_MOCK_LLM = False  # 컴파일은 Mock, Dreaming은 기록하는 가짜 LLM으로
    summary = run_dreaming()

    assert summary["source_version_ids"] == [str(text_v2.id)]
    _assert_skipped(summary, local_v2)
    assert len(llm_messages) == 1
    assert all("LOCAL_ONLY_V2" not in message for message in llm_messages)
