import hashlib
import json
import pathlib
import re
import subprocess
import sys
from collections import Counter

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command

ROOT = pathlib.Path(__file__).resolve().parents[3]
SEEDS_DIR = ROOT / "backend" / "seeds"
SOURCES_DIR = SEEDS_DIR / "sources"

# 순번은 리스트 위치 + 1이고, 문서·청크 ID의 문서순번이 된다
SOURCE_FILES = [
    "01-initial-rag-notes.md",
    "02-initial-search-notes.md",
    "03-reinforce-hybrid-rrf.md",
    "04-conflict-chunk-size.md",
    "05-noise-cafe-review.md",
]
INITIAL_DOC_NOS = [1, 2]
EXPECTED_ROLES = {"초기": 2, "보강": 1, "충돌": 1, "노이즈": 1}


def _document_id(doc_no):
    return f"00000002-0000-4000-8000-{doc_no:012d}"


def _chunk_id(doc_no, ordinal):
    return f"00000004-0000-4000-8000-{doc_no:06d}{ordinal:06d}"


def _source_path(doc_no):
    return SOURCES_DIR / SOURCE_FILES[doc_no - 1]


def _paragraphs(doc_no):
    text = _source_path(doc_no).read_text(encoding="utf-8")
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def _load_demo():
    call_command("loaddata", "demo")


def test_sources_dir_has_exactly_five_seed_files():
    assert sorted(p.name for p in SOURCES_DIR.glob("*.md")) == SOURCE_FILES


def test_sources_readme_table_lists_role_per_file():
    lines = (SEEDS_DIR / "README.md").read_text(encoding="utf-8").splitlines()
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in lines if "|" in ln]
    headers = [r for r in rows if "파일" in r and "역할" in r]
    assert headers, "README에 파일·역할 표 없음"
    file_col, role_col = headers[0].index("파일"), headers[0].index("역할")
    roles = {
        r[file_col].strip("`"): r[role_col]
        for r in rows
        if len(r) > max(file_col, role_col) and r[file_col].strip("`") in SOURCE_FILES
    }
    assert sorted(roles) == SOURCE_FILES
    assert Counter(roles.values()) == EXPECTED_ROLES


def test_build_fixture_is_deterministic_and_matches_committed_demo(tmp_path):
    outputs = [tmp_path / "a.json", tmp_path / "b.json"]
    for out in outputs:
        subprocess.run(
            [sys.executable, "seeds/build_fixture.py", str(out)], cwd=ROOT / "backend", check=True
        )
    assert outputs[0].read_bytes() == outputs[1].read_bytes()
    assert outputs[0].read_bytes() == (SEEDS_DIR / "demo.json").read_bytes()
    for name in ("dreaming.json", "demo_sources.json"):
        assert (outputs[0].parent / name).read_bytes() == (SEEDS_DIR / name).read_bytes()


@pytest.mark.django_db
def test_loaddata_demo_creates_five_pages_with_current_versions():
    _load_demo()
    pages = apps.get_model("wiki", "WikiPage").objects.all()
    assert pages.count() == 5
    WikiVersion = apps.get_model("wiki", "WikiVersion")
    for page in pages:
        assert WikiVersion.objects.filter(
            wiki_page=page, version_no=page.current_version_no
        ).exists(), page.slug


@pytest.mark.django_db
def test_loaddata_demo_preset_schemas_match_api_example_and_versions_use_first():
    _load_demo()
    examples = json.loads((ROOT / "docs" / "contracts" / "api_examples.json").read_text("utf-8"))
    expected = examples["GET /api/schemas/"]["examples"][0]["body"]["results"]
    schemas = apps.get_model("wiki", "WikiSchema").objects.order_by("id")
    actual = [
        {
            "id": str(s.id),
            "name": s.name,
            "mode": s.mode,
            "revision": s.revision,
            "rules_json": s.rules_json,
            "created_at": s.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        for s in schemas
    ]
    assert actual == expected
    versions = apps.get_model("wiki", "WikiVersion").objects.all()
    assert versions.count() == 5
    assert {str(v.schema_id) for v in versions} == {expected[0]["id"]}


@pytest.mark.django_db
def test_loaddata_demo_source_versions_match_initial_seed_files():
    _load_demo()
    assert apps.get_model("collector", "SourceDocument").objects.count() == len(INITIAL_DOC_NOS)
    SourceVersion = apps.get_model("collector", "SourceVersion")
    for doc_no in INITIAL_DOC_NOS:
        version = SourceVersion.objects.get(document_id=_document_id(doc_no))
        assert version.body_md == _source_path(doc_no).read_text(encoding="utf-8")
        assert version.content_hash == hashlib.sha256(_source_path(doc_no).read_bytes()).hexdigest()


@pytest.mark.django_db
def test_loaddata_demo_chunks_match_source_paragraphs():
    _load_demo()
    SourceChunk = apps.get_model("collector", "SourceChunk")
    for doc_no in INITIAL_DOC_NOS:
        chunks = SourceChunk.objects.filter(
            source_version__document_id=_document_id(doc_no)
        ).order_by("ordinal")
        actual = [(str(c.id), c.ordinal, c.locator, c.body_text) for c in chunks]
        expected = [
            (_chunk_id(doc_no, i), i, f"p{i}", text)
            for i, text in enumerate(_paragraphs(doc_no), start=1)
        ]
        assert actual == expected


@pytest.mark.django_db
def test_loaddata_demo_citations_quote_chunk_and_reference_sentence():
    _load_demo()
    citations = apps.get_model("wiki", "WikiCitation").objects.select_related(
        "source_chunk", "wiki_version"
    )
    assert citations.exists()
    for citation in citations:
        assert citation.quote_text in citation.source_chunk.body_text, citation.id
        sentence_ids = {s["sentence_id"] for s in citation.wiki_version.sentences_json}
        assert citation.sentence_id in sentence_ids, citation.id


@pytest.mark.django_db
def test_loaddata_demo_llm_sentences_have_citations():
    _load_demo()
    WikiCitation = apps.get_model("wiki", "WikiCitation")
    for version in apps.get_model("wiki", "WikiVersion").objects.all():
        for sentence in version.sentences_json:
            if not sentence["user_edited"]:
                assert WikiCitation.objects.filter(
                    wiki_version=version, sentence_id=sentence["sentence_id"]
                ).exists(), (version.id, sentence["sentence_id"])


@pytest.mark.django_db
def test_loaddata_demo_creates_single_demo_user():
    _load_demo()
    assert get_user_model().objects.filter(email="demo@local").count() == 1


@pytest.mark.django_db
def test_loaddata_demo_wiki_versions_have_empty_metadata():
    _load_demo()
    versions = apps.get_model("wiki", "WikiVersion").objects.all()
    assert versions.count() == 5
    assert [v.metadata_json for v in versions] == [{}] * 5
