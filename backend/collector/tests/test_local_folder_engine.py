"""로컬 폴더 Markdown 수집 엔진 핵심 동작 테스트."""

import hashlib

import pytest
from django.utils import timezone

from collector.ingest.local_folder import LocalFolder, collect_local_folder
from collector.models import SourceChunk, SourceDocument, SourceVersion
from wiki.models import Job


def _folder(tmp_path) -> LocalFolder:
    root = tmp_path / "inbox"
    root.mkdir(exist_ok=True)
    return LocalFolder(id="inbox", name="inbox", root=str(root))


@pytest.mark.django_db
def test_first_collect_creates_documents_and_rescan_is_unchanged(tmp_path):
    folder = _folder(tmp_path)
    (tmp_path / "inbox" / "rag.md").write_text("# RAG\n\n검색 증강 생성이다.\n", encoding="utf-8")
    sub = tmp_path / "inbox" / "notes"
    sub.mkdir()
    (sub / "bm25.md").write_text("# BM25\n\n키워드 검색 알고리즘이다.\n", encoding="utf-8")

    first = collect_local_folder(folder)
    assert first["counts"]["created"] == 2
    assert first["documents_collected"] == 2
    assert len(first["source_document_ids"]) == 2
    assert SourceDocument.objects.count() == 2
    assert SourceChunk.objects.count() >= 2

    # external_id는 local: + sha256(folder_id/relative_path)
    doc = SourceDocument.objects.get(title="notes/bm25.md")
    expected = "local:" + hashlib.sha256(b"inbox/notes/bm25.md").hexdigest()
    assert doc.external_id == expected
    assert doc.original_url is None

    second = collect_local_folder(folder)
    assert second["counts"]["unchanged"] == 2
    assert second["documents_collected"] == 0
    assert second["source_document_ids"] == []


@pytest.mark.django_db
@pytest.mark.parametrize("during_save", [False, True])
def test_archived_file_stays_hidden_when_the_folder_is_collected_again(
    tmp_path, monkeypatch, during_save
):
    from collector.ingest import local_folder

    folder = _folder(tmp_path)
    md = tmp_path / "inbox" / "note.md"
    md.write_text("# v1\n\n첫 번째 내용.", encoding="utf-8")
    collect_local_folder(folder)
    if during_save:
        save = local_folder.save_source_version

        def archive_then_save(draft):
            SourceDocument.objects.update(archived_at=timezone.now())
            return save(draft)

        monkeypatch.setattr(local_folder, "save_source_version", archive_then_save)
    else:
        SourceDocument.objects.update(archived_at=timezone.now())

    md.write_text("# v2\n\n두 번째 내용.", encoding="utf-8")
    again = collect_local_folder(folder)

    assert again["counts"]["excluded"] == 1 and again["counts"]["updated"] == 0
    assert again["source_document_ids"] == []
    assert again["issues"] == [
        {"relative_path": "note.md", "outcome": "excluded", "reason": "archived"}
    ]
    assert SourceVersion.objects.count() == 1
    assert SourceDocument.objects.get().archived_at is not None


@pytest.mark.django_db
def test_modified_file_creates_v2_and_restored_content_is_reported(tmp_path):
    folder = _folder(tmp_path)
    md = tmp_path / "inbox" / "note.md"
    md.write_text("# v1\n\n첫 번째 내용.", encoding="utf-8")
    collect_local_folder(folder)

    md.write_text("# v2\n\n두 번째 내용.", encoding="utf-8")
    updated = collect_local_folder(folder)
    assert updated["counts"]["updated"] == 1
    assert SourceVersion.objects.count() == 2

    # v1 내용으로 되돌리면 불변 content_hash 중복으로 저장하지 않고 restored_unsupported로 보고
    md.write_text("# v1\n\n첫 번째 내용.", encoding="utf-8")
    restored = collect_local_folder(folder)
    assert restored["counts"]["restored_unsupported"] == 1
    assert SourceVersion.objects.count() == 2


@pytest.mark.django_db
def test_skips_hidden_symlink_non_markdown_and_invalid_utf8(tmp_path):
    folder = _folder(tmp_path)
    root = tmp_path / "inbox"
    (root / ".hidden.md").write_text("숨김", encoding="utf-8")
    (root / "plain.txt").write_text("텍스트", encoding="utf-8")
    (root / "empty.md").write_text("   \n", encoding="utf-8")
    (root / "broken.md").write_bytes(b"\xff\xfe")
    outside = tmp_path / "outside.md"
    outside.write_text("외부 파일", encoding="utf-8")
    (root / "link.md").symlink_to(outside)

    summary = collect_local_folder(folder)
    assert summary["documents_collected"] == 0
    assert summary["counts"]["excluded"] == 3
    assert summary["counts"]["failed"] == 2
    reasons = {item["relative_path"]: item["reason"] for item in summary["issues"]}
    assert reasons == {
        ".hidden.md": "hidden",
        "plain.txt": "not_markdown",
        "link.md": "symlink",
        "empty.md": "empty",
        "broken.md": "not_utf8",
    }


@pytest.mark.django_db
def test_scan_limit_caps_number_of_files_and_does_not_create_compile_job(tmp_path, settings):
    settings.LOCAL_SOURCE_MAX_FILES = 2
    folder = _folder(tmp_path)
    for name in ("a.md", "b.md", "c.md"):
        (tmp_path / "inbox" / name).write_text(f"# {name}\n\n본문 내용.", encoding="utf-8")

    summary = collect_local_folder(folder)
    assert summary["counts"]["created"] == 2
    assert summary["counts"]["excluded"] == 1
    assert summary["limit_reached"] is True
    assert not Job.objects.filter(job_type=Job.JobType.COMPILE).exists()


@pytest.mark.django_db
def test_settled_unchanged_file_skips_read_via_mtime_and_size_fast_path(tmp_path, monkeypatch):
    import builtins
    import os
    import time

    folder = _folder(tmp_path)
    md = tmp_path / "inbox" / "note.md"
    md.write_text("# v1\n\n첫 번째 내용.", encoding="utf-8")
    old_ts = time.time() - 10
    os.utime(md, (old_ts, old_ts))

    first = collect_local_folder(folder)
    assert first["counts"]["created"] == 1
    meta = SourceVersion.objects.get().metadata_json
    assert meta["size"] == md.stat().st_size and meta["mtime_ns"] == md.stat().st_mtime_ns

    real_open = builtins.open

    def fail_if_read(path, *args, **kwargs):
        if str(path) == str(md.resolve()):
            raise AssertionError("unchanged settled file should not be opened")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", fail_if_read)
    second = collect_local_folder(folder)
    assert second["counts"]["unchanged"] == 1

    # 파일이 수정되면 다시 읽어 새 버전을 만든다
    monkeypatch.setattr(builtins, "open", real_open)
    md.write_text("# v2\n\n바뀐 내용이다.", encoding="utf-8")
    third = collect_local_folder(folder)
    assert third["counts"]["updated"] == 1
    assert SourceVersion.objects.count() == 2
