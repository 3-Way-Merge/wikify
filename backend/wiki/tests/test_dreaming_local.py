"""등록된 local_file 원문은 Dreaming에서 기본적으로 변경 감지·증분 처리된다.

삭제해 숨긴(archived) 로컬 원문만 계속 제외한다.
"""

import hashlib
import pathlib
import re

import pytest
from django.core.management import call_command

from collector.models import SourceChunk, SourceDocument, SourceVersion
from wiki import llm
from wiki.compaction import linked_source_chunks
from wiki.compiler.output import LlmDreamingResult
from wiki.compiler.service import compile_sources
from wiki.models import WikiCitation, WikiPage
from wiki.services import run_dreaming, select_sources
from wiki.versions import current_version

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


def test_local_document_is_selected_by_dreaming_unless_archived(demo, llm_messages, settings):
    """등록된 local_file 원문도 기본적으로 Dreaming 대상이며, 숨긴 원문만 빠진다."""
    local = _add("local_file", "rrf.md", _seed("03-reinforce-hybrid-rrf.md") + "\n\nLOCAL_ONLY_V1")
    text = _add("text", "chunk.md", _seed("04-conflict-chunk-size.md"))
    archived = _add("local_file", "hidden.md", _seed("05-noise-cafe-review.md"))
    from django.utils import timezone

    SourceDocument.objects.filter(pk=archived.document_id).update(archived_at=timezone.now())

    assert {v.id for v in select_sources()} == {local.id, text.id}

    settings.USE_MOCK_LLM = False
    summary = run_dreaming()

    assert set(summary["source_version_ids"]) == {str(local.id), str(text.id)}
    assert str(archived.id) not in summary["source_version_ids"]
    assert any("LOCAL_ONLY_V1" in message for message in llm_messages)


def test_compiled_local_document_v2_is_dreamed_and_remapped_in_compaction(
    demo, llm_messages, settings
):
    """컴파일된 local_file의 v2도 Dreaming 대상이 되고 Compaction에서 v2 청크로 바뀐다."""
    local_text = _seed("03-reinforce-hybrid-rrf.md")
    local_v1 = _add("local_file", "rrf.md", local_text)
    compile_sources([str(local_v1.document_id)], SCHEMA_ID)
    page = WikiPage.objects.get(slug=f"doc-{local_v1.document_id.hex[-8:]}")
    assert WikiCitation.objects.filter(source_chunk__source_version=local_v1).exists()

    local_v2 = _add(
        "local_file", "rrf.md", local_text + "\n\nLOCAL_ONLY_V2 새 문단.", local_v1.document, 2
    )
    assert [v.id for v in select_sources()] == [local_v2.id]

    settings.USE_MOCK_LLM = False
    summary = run_dreaming()

    assert summary["source_version_ids"] == [str(local_v2.id)]
    assert any("LOCAL_ONLY_V2" in message for message in llm_messages)
    remapped = linked_source_chunks(current_version(page), processed={str(local_v2.id)})
    assert {c.source_version_id for _, chunks in remapped for c in chunks} == {local_v2.id}


def test_run_dreaming_refreshes_registered_local_folder_before_selecting(
    demo, tmp_path, settings, monkeypatch
):
    md = tmp_path / "inbox.md"
    md.write_text("# 로컬 노트\n\n첫 버전의 충분한 문장이다.", encoding="utf-8")
    settings.LOCAL_SOURCE_ROOTS = {"notes": str(tmp_path)}
    monkeypatch.setattr(
        "wiki.services.contracts.search_wiki", lambda query, top_k=5, mode="hybrid": []
    )

    first = run_dreaming()
    assert len(first["source_version_ids"]) == 1

    md.write_text("# 로컬 노트\n\n수정된 두 번째 버전의 충분한 문장이다.", encoding="utf-8")
    second = run_dreaming()
    assert len(second["source_version_ids"]) == 1
    assert SourceVersion.objects.filter(document__source_type="local_file").count() == 2
