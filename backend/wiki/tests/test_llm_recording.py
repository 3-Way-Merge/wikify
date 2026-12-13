import json
import uuid
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from search_rag import contracts
from wiki import llm
from wiki.compiler import mock
from wiki.compiler.output import LlmDreamingResult
from wiki.compiler.service import compile_sources, load_sources
from wiki.models import Proposal, WikiPage, WikiSchema
from wiki.services import run_dreaming
from wiki.tests.test_dreaming import PAGE_IDS, _add_source
from wiki.versions import current_version

DOC_IDS = ["00000002-0000-4000-8000-000000000001", "00000002-0000-4000-8000-000000000002"]
SCHEMA_ID = "00000005-0000-4000-8000-000000000001"


@pytest.fixture
def recordings(tmp_path, monkeypatch):
    monkeypatch.setattr(mock, "RECORDINGS_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def seeded(db):
    call_command("loaddata", "demo", verbosity=0)


def _recorded_compile():
    """실제 LLM이 낸 것처럼, 다른 slug와 다른 환경의 청크 ID를 가진 출력."""
    output = mock.compile_result(load_sources(DOC_IDS), {"sections": ["개요"]})
    for page in output.pages:
        page.slug = f"recorded-{page.slug}"
        for sentence in page.sentences:
            for citation in sentence.citations:
                citation.source_chunk_id = str(uuid.uuid4())
    return output


@pytest.fixture
def no_wiki(db):
    """시연 대본의 시작 상태: 사용자·프리셋·초기 원문 2건만 있고 위키는 없다."""
    call_command("loaddata", "demo_sources", verbosity=0)
    assert not WikiPage.objects.exists()


def test_committed_recordings_replay_the_demo_script(no_wiki, monkeypatch, settings):
    """커밋된 녹화 4건(시연 대본)이 지금 코드로 끝까지 재생되는지 (다시 녹화하면 유료 호출)."""
    real_dir = Path(settings.BASE_DIR) / "seeds" / "llm_recordings"
    monkeypatch.setattr(mock, "RECORDINGS_DIR", real_dir)
    call_command("loaddata", "dreaming", verbosity=0)

    compiled = compile_sources(DOC_IDS, SCHEMA_ID)
    dreamed = run_dreaming()

    assert compiled["pages_created"] == 6 and compiled["failed_pages"] == []
    assert dreamed["failed_source_version_ids"] == []
    counts = {k: dreamed[k] for k in ("pages_updated", "pages_created", "proposals_created")}
    assert counts == {"pages_updated": 2, "pages_created": 1, "proposals_created": 3}


def test_recording_is_not_replayed_for_another_schema(no_wiki, monkeypatch, settings):
    """같은 원문이라도 다른 프리셋(이슈 브리핑)으로 컴파일하면 개념 위키 녹화를 쓰지 않는다."""
    monkeypatch.setattr(
        mock, "RECORDINGS_DIR", Path(settings.BASE_DIR) / "seeds" / "llm_recordings"
    )
    briefing = WikiSchema.objects.get(mode="preset", name="이슈 브리핑")

    summary = compile_sources(DOC_IDS, str(briefing.id))

    first_section = briefing.rules_json["sections"][0]
    pages = list(WikiPage.objects.all())
    assert summary["failed_pages"] == [] and not any(p.slug == "vector-search" for p in pages)
    assert all(current_version(p).body_md.startswith(f"## {first_section}") for p in pages)


def test_compile_replays_recording_with_chunk_ids_resolved_by_quote(seeded, recordings):
    (recordings / "compile-initial.json").write_text(_recorded_compile().model_dump_json())

    summary = compile_sources(DOC_IDS, SCHEMA_ID)

    assert summary["pages_created"] == 2 and summary["failed_pages"] == []
    assert WikiPage.objects.filter(slug__startswith="recorded-").count() == 2


def test_recording_whose_quotes_are_not_in_input_falls_back_to_mechanical(seeded, recordings):
    output = _recorded_compile()
    output.pages[0].sentences[0].citations[0].quote_text = "입력 원문 어디에도 없는 문장입니다."
    (recordings / "compile-initial.json").write_text(output.model_dump_json())

    compile_sources(DOC_IDS, SCHEMA_ID)

    assert not WikiPage.objects.filter(slug__startswith="recorded-").exists()
    assert WikiPage.objects.filter(slug__startswith="doc-").count() == 2


def test_dreaming_replays_conflict_recording_even_without_search_hits(seeded, recordings):
    version = _add_source("04-conflict-chunk-size.md")
    quote = version.sourcechunk_set.get(ordinal=2).body_text.split(". ")[0] + "."
    recorded = LlmDreamingResult.model_validate(
        {
            "relevant": True,
            "updates": [
                {
                    "slug": "chunking",
                    "change_summary": "청크 크기 권장값 갱신",
                    "ops": [
                        {
                            "op": "replace",
                            "sentence_id": "s1",
                            "section_title": None,
                            "text": "최근 벤치마크는 더 작은 청크를 권한다.",
                            "citations": [{"source_chunk_id": "old-env-id", "quote_text": quote}],
                        }
                    ],
                }
            ],
            "new_pages": [],
        }
    )
    (recordings / "dreaming-conflict.json").write_text(recorded.model_dump_json())

    summary = run_dreaming()

    assert summary["proposals_created"] == 1
    assert Proposal.objects.get().wiki_page.slug == "chunking"


def test_dreaming_replays_noise_recording_without_citations(seeded, recordings, monkeypatch):
    version = _add_source("05-noise-cafe-review.md")
    chunks = list(version.sourcechunk_set.order_by("ordinal"))
    noise = {"relevant": False, "updates": [], "new_pages": []}
    noise["input_quote"] = mock.input_quote(chunks)
    (recordings / "dreaming-noise.json").write_text(json.dumps(noise, ensure_ascii=False))
    # 검색이 후보를 내도(기계적 Mock이라면 보강했을 상황) 녹화대로 무시해야 한다
    hits = [{"wiki_page_id": PAGE_IDS["rag"]}]
    monkeypatch.setattr(contracts, "search_wiki", lambda query, top_k=5, mode="hybrid": hits)

    summary = run_dreaming()

    assert summary["pages_updated"] == 0 and summary["proposals_created"] == 0
    assert summary["source_version_ids"] == [str(version.id)]


def test_stale_dreaming_recording_falls_back_to_mechanical_on_repair(seeded, recordings):
    version = _add_source("04-conflict-chunk-size.md")
    quote = version.sourcechunk_set.get(ordinal=2).body_text.split(". ")[0] + "."
    op = {"op": "replace", "sentence_id": "s99", "section_title": None, "text": "바뀐 문장."}
    op["citations"] = [{"source_chunk_id": "old-env-id", "quote_text": quote}]
    stale = {"relevant": True, "new_pages": []}
    stale["updates"] = [{"slug": "chunking", "change_summary": "갱신", "ops": [op]}]
    (recordings / "dreaming-stale.json").write_text(json.dumps(stale, ensure_ascii=False))

    summary = run_dreaming()

    assert summary["failed_source_version_ids"] == []
    assert WikiPage.objects.get(slug="chunking").current_version_no == 2


def test_dreaming_recording_is_not_replayed_when_target_sentence_differs(seeded, recordings):
    version = _add_source("04-conflict-chunk-size.md")
    quote = version.sourcechunk_set.get(ordinal=2).body_text.split(". ")[0] + "."
    op = {"op": "delete", "sentence_id": "s1", "section_title": None, "text": ""}
    op["citations"] = [{"source_chunk_id": "old-env-id", "quote_text": quote}]
    recorded = {"relevant": True, "new_pages": []}
    recorded["updates"] = [{"slug": "chunking", "change_summary": "삭제", "ops": [op]}]
    # 녹화 때의 s1은 지금 fixture의 s1과 다른 문장이었다
    recorded["target_texts"] = {"chunking#s1": "녹화 당시 위키에만 있던 다른 문장이다."}
    (recordings / "dreaming-other-wiki.json").write_text(json.dumps(recorded, ensure_ascii=False))

    summary = run_dreaming()

    assert summary["proposals_created"] == 0 and not Proposal.objects.exists()


def test_record_llm_dreaming_saves_target_texts(seeded, recordings, settings, monkeypatch):
    settings.USE_MOCK_LLM = False
    settings.LLM_API_KEY = "sk-ant-test-key"
    version = _add_source("04-conflict-chunk-size.md")
    quote = version.sourcechunk_set.get(ordinal=2).body_text.split(". ")[0] + "."
    op = {"op": "replace", "sentence_id": "s1", "section_title": None, "text": "바뀐 문장."}
    op["citations"] = [{"source_chunk_id": str(version.sourcechunk_set.get(ordinal=2).id)}]
    op["citations"][0]["quote_text"] = quote
    output = LlmDreamingResult.model_validate(
        {
            "relevant": True,
            "updates": [{"slug": "chunking", "change_summary": "갱신", "ops": [op]}],
            "new_pages": [],
        }
    )
    monkeypatch.setattr(llm, "invoke_structured", lambda messages, schema: output)

    call_command(
        "record_llm",
        "dreaming",
        "--name",
        "c",
        "--source-version",
        str(version.id),
        "--candidates",
        "chunking",
    )

    saved = json.loads((recordings / "dreaming-c.json").read_text())
    s1 = current_version(WikiPage.objects.get(slug="chunking")).sentences_json[0]
    assert saved["target_texts"] == {"chunking#s1": s1["text"]}


def test_record_llm_saves_only_verified_output(seeded, recordings, settings, monkeypatch):
    settings.USE_MOCK_LLM = False
    settings.LLM_API_KEY = "sk-ant-test-key"
    good = mock.compile_result(load_sources(DOC_IDS), {"sections": ["개요"]})
    monkeypatch.setattr(llm, "invoke_structured", lambda messages, schema: good)

    call_command(
        "record_llm", "compile", "--name", "initial", "--documents", *DOC_IDS, "--schema", SCHEMA_ID
    )

    saved = json.loads((recordings / "compile-initial.json").read_text())
    assert "invalid_pages" not in saved and len(saved["input_quote"]) >= mock.MIN_QUOTE_LEN
    assert WikiPage.objects.filter(slug__startswith="doc-").count() == 0  # DB는 그대로

    bad = mock.compile_result(load_sources(DOC_IDS), {"sections": ["개요"]})
    bad.pages[0].sentences[0].citations[0].quote_text = "원문에 없는 위조 인용문입니다만 깁니다."
    monkeypatch.setattr(llm, "invoke_structured", lambda messages, schema: bad)
    with pytest.raises(CommandError, match="검증을 통과하지 못해"):
        call_command(
            "record_llm", "compile", "--name", "bad", "--documents", *DOC_IDS, "--schema", SCHEMA_ID
        )
    assert not (recordings / "compile-bad.json").exists()


def test_record_llm_refuses_mock_mode(db):
    with pytest.raises(CommandError, match="LLM 키"):
        call_command("record_llm", "compile", "--name", "x")
