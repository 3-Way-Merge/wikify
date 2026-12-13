"""시드 원본(manifest.json, sources/, wiki/)에서 Django fixture를 생성한다.

- demo.json: 사용자·프리셋 스키마·초기 원문 2건·위키 5건
- dreaming.json: Dreaming 시연 때 "밤사이 수집된" 원문 3건(보강·충돌·노이즈)
- demo_sources.json: demo.json에서 위키만 뺀 것(빈 위키에서 컴파일하는 시연 대본·녹화 재생용)
"""

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

SEEDS_DIR = Path(__file__).resolve().parent
SOURCES_DIR = SEEDS_DIR / "sources"
WIKI_DIR = SEEDS_DIR / "wiki"
MANIFEST_PATH = SEEDS_DIR / "manifest.json"
SCHEMAS_PATH = SEEDS_DIR / "schemas.json"
DEFAULT_OUTPUT_PATH = SEEDS_DIR / "demo.json"
DREAMING_OUTPUT_PATH = SEEDS_DIR / "dreaming.json"
SOURCES_ONLY_OUTPUT_PATH = SEEDS_DIR / "demo_sources.json"
WIKI_MODELS = {"wiki.wikipage", "wiki.wikiversion", "wiki.wikicitation", "wiki.wikirelation"}
# 토픽 수집 DAG가 도는 시각(UTC 17:00 = KST 02:00). 그날 밤 Dreaming(KST 03:00)의 입력이 된다
DREAMING_COLLECTED_AT = "2026-12-07T17:00:00Z"

TABLE_SOURCE_DOCUMENT = 2
TABLE_SOURCE_VERSION = 3
TABLE_SOURCE_CHUNK = 4
TABLE_WIKI_SCHEMA = 5
TABLE_WIKI_PAGE = 6
TABLE_WIKI_VERSION = 7
TABLE_WIKI_CITATION = 8


def _seed_uuid(table_no: int, seq: int) -> str:
    return f"{table_no:08d}-0000-4000-8000-{seq:012d}"


def _chunk_uuid(doc_no: int, ordinal: int) -> str:
    return f"{TABLE_SOURCE_CHUNK:08d}-0000-4000-8000-{doc_no:06d}{ordinal:06d}"


def _split_paragraphs(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]


def _source_records(sources, collected_at: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """원문 문서·버전·문단 청크 레코드와 {청크 ID: 본문}."""
    source_docs: list[dict[str, Any]] = []
    source_versions: list[dict[str, Any]] = []
    source_chunks: list[dict[str, Any]] = []
    chunks_by_id: dict[str, str] = {}

    for src in sources:
        doc_no: int = src["order"]
        doc_id = _seed_uuid(TABLE_SOURCE_DOCUMENT, doc_no)
        version_id = _seed_uuid(TABLE_SOURCE_VERSION, doc_no)

        raw_bytes = (SOURCES_DIR / src["file"]).read_bytes()
        body_md = raw_bytes.decode("utf-8")
        content_hash = hashlib.sha256(raw_bytes).hexdigest()

        source_docs.append(
            {
                "model": "collector.sourcedocument",
                "pk": doc_id,
                "fields": {
                    "topic": None,
                    "source_type": src["source_type"],
                    "external_id": src["external_id"],
                    "title": src["title"],
                    "original_url": src["original_url"],
                    "collected_at": collected_at,
                },
            }
        )
        source_versions.append(
            {
                "model": "collector.sourceversion",
                "pk": version_id,
                "fields": {
                    "document": doc_id,
                    "version_no": 1,
                    "content_hash": content_hash,
                    "body_md": body_md,
                    "metadata_json": None,
                    "created_at": collected_at,
                },
            }
        )

        for ordinal, paragraph in enumerate(_split_paragraphs(body_md), start=1):
            chunk_id = _chunk_uuid(doc_no, ordinal)
            chunks_by_id[chunk_id] = paragraph
            source_chunks.append(
                {
                    "model": "collector.sourcechunk",
                    "pk": chunk_id,
                    "fields": {
                        "source_version": version_id,
                        "locator": f"p{ordinal}",
                        "body_text": paragraph,
                        "ordinal": ordinal,
                    },
                }
            )

    return source_docs + source_versions + source_chunks, chunks_by_id


def build_dreaming_fixture() -> list[dict[str, Any]]:
    """Dreaming 시연용 원문 3건. demo.json을 먼저 적재한 DB에 더한다."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    nightly = [src for src in manifest["sources"] if src["role"] != "초기"]
    return _source_records(nightly, DREAMING_COLLECTED_AT)[0]


def build_fixture() -> list[dict[str, Any]]:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    timestamp: str = manifest["timestamp"]

    records: list[dict[str, Any]] = []

    records.append(
        {
            "model": "auth.user",
            "pk": 1,
            "fields": {
                "username": "demo@local",
                "email": "demo@local",
                "password": "!",
                "is_active": True,
                "is_staff": False,
                "is_superuser": False,
                "date_joined": timestamp,
            },
        }
    )

    schemas = json.loads(SCHEMAS_PATH.read_text(encoding="utf-8"))
    for schema in schemas:
        records.append(
            {
                "model": "wiki.wikischema",
                "pk": _seed_uuid(TABLE_WIKI_SCHEMA, schema["order"]),
                "fields": {
                    "name": schema["name"],
                    "mode": "preset",
                    "revision": 1,
                    "rules_json": schema["rules_json"],
                    "created_at": timestamp,
                },
            }
        )
    schema_id = _seed_uuid(TABLE_WIKI_SCHEMA, 1)

    initial_sources = [src for src in manifest["sources"] if src["role"] == "초기"]
    source_records, chunks_by_id = _source_records(initial_sources, timestamp)
    records.extend(source_records)

    wiki_pages: list[dict[str, Any]] = []
    wiki_versions: list[dict[str, Any]] = []
    wiki_citations: list[dict[str, Any]] = []
    citation_no = 0

    for wiki_no, slug in enumerate(manifest["wiki"], start=1):
        wiki_data = json.loads((WIKI_DIR / f"{slug}.json").read_text(encoding="utf-8"))
        page_id = _seed_uuid(TABLE_WIKI_PAGE, wiki_no)
        version_id = _seed_uuid(TABLE_WIKI_VERSION, wiki_no)

        wiki_pages.append(
            {
                "model": "wiki.wikipage",
                "pk": page_id,
                "fields": {
                    "slug": wiki_data["slug"],
                    "title": wiki_data["title"],
                    "current_version_no": 1,
                    "user_edited": False,
                    "updated_at": timestamp,
                },
            }
        )

        sentences_json = [
            {
                "sentence_id": sentence["sentence_id"],
                "text": sentence["text"],
                "user_edited": False,
            }
            for sentence in wiki_data["sentences"]
        ]
        wiki_versions.append(
            {
                "model": "wiki.wikiversion",
                "pk": version_id,
                "fields": {
                    "wiki_page": page_id,
                    "schema": schema_id,
                    "version_no": 1,
                    "body_md": wiki_data["body_md"],
                    "sentences_json": sentences_json,
                    "change_summary": wiki_data["change_summary"],
                    "author_type": "llm",
                    "metadata_json": wiki_data.get("metadata", {}),
                    "created_at": timestamp,
                },
            }
        )

        for sentence in wiki_data["sentences"]:
            sentence_id = sentence["sentence_id"]
            for citation in sentence["citations"]:
                chunk_id = citation["source_chunk_id"]
                quote_text = citation["quote_text"]
                if chunk_id not in chunks_by_id:
                    raise ValueError(
                        f"{slug}/{sentence_id}: source_chunk_id가 생성된 청크에 없습니다: "
                        f"{chunk_id}"
                    )
                if quote_text not in chunks_by_id[chunk_id]:
                    raise ValueError(
                        f"{slug}/{sentence_id}: quote_text가 청크 {chunk_id}의 부분 문자열이 "
                        f"아닙니다: {quote_text!r}"
                    )
                citation_no += 1
                wiki_citations.append(
                    {
                        "model": "wiki.wikicitation",
                        "pk": _seed_uuid(TABLE_WIKI_CITATION, citation_no),
                        "fields": {
                            "wiki_version": version_id,
                            "sentence_id": sentence_id,
                            "source_chunk": chunk_id,
                            "quote_text": quote_text,
                        },
                    }
                )

    records.extend(wiki_pages)
    records.extend(wiki_versions)
    records.extend(wiki_citations)

    return records


def _write(path: Path, records: list[dict[str, Any]]) -> None:
    path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    """인자로 demo.json 출력 경로를 받을 수 있다. 나머지 fixture는 같은 폴더에 쓴다."""
    output_path = Path(argv[1]) if len(argv) > 1 else DEFAULT_OUTPUT_PATH
    try:
        records = build_fixture()
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    _write(output_path, records)
    _write(output_path.with_name(DREAMING_OUTPUT_PATH.name), build_dreaming_fixture())
    sources_only = [r for r in records if r["model"] not in WIKI_MODELS]
    _write(output_path.with_name(SOURCES_ONLY_OUTPUT_PATH.name), sources_only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
