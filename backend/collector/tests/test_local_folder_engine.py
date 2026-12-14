"""로컬 폴더 수집 엔진 `collect_local_folder` 완료 기준 7~13·21 (Run 01 local-markdown-ingest).

아직 없는 모듈은 테스트 함수 안에서 import한다. 수집 단계에서 파일 전체가 멈추지 않고
테스트마다 실패 사유가 보이게 하려는 것이다.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import unicodedata

import pytest

from collector.ingest.extractors import MAX_TEXT_BYTES
from collector.models import SourceChunk, SourceDocument, SourceVersion
from wiki.models import Job

pytestmark = pytest.mark.django_db

FOLDER_ID = "inbox"
# 폴더 ID와 다른 이름이라 경로가 새면 이 문자열로 잡힌다
ROOT_NAME = "vault-zz91"
COUNT_KEYS = {
    "scanned",
    "created",
    "updated",
    "unchanged",
    "restored_unsupported",
    "excluded",
    "failed",
}


@pytest.fixture
def root(settings, tmp_path):
    path = tmp_path / ROOT_NAME
    path.mkdir()
    settings.LOCAL_SOURCE_ROOTS = {FOLDER_ID: str(path)}
    settings.LOCAL_SOURCE_MAX_FILES = 100
    settings.LOCAL_SOURCE_MAX_TOTAL_BYTES = 20 * 1024 * 1024
    return path


@pytest.fixture(autouse=True)
def llm_calls(monkeypatch):
    """LLM·임베딩 진입점이 불리면 기록하고 실패한다(완료 기준 13)."""
    calls = []

    def tripwire(*args, **kwargs):
        calls.append(args)
        raise AssertionError("가져오기 중 LLM·임베딩 호출")

    for target in (
        "wiki.llm.invoke_structured",
        "wiki.llm.init_chat_model",
        "langchain.chat_models.init_chat_model",
        "langchain.embeddings.init_embeddings",
        "wiki.llm_cli.invoke",
        "wiki.llm_cli._run",
    ):
        monkeypatch.setattr(target, tripwire)
    return calls


def test_scan_limit_settings_have_contract_defaults():
    """완료 기준 6·12: 설정에 허용 루트 사전과 상한 기본값(100개, 20MiB)이 있다."""
    from django.conf import settings

    assert isinstance(settings.LOCAL_SOURCE_ROOTS, dict)
    assert settings.LOCAL_SOURCE_MAX_FILES == 100
    assert settings.LOCAL_SOURCE_MAX_TOTAL_BYTES == 20 * 1024 * 1024


def _collect():
    from collector.ingest.local_folder import collect_local_folder, get_folder

    return collect_local_folder(get_folder(FOLDER_ID))


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _external_id(relative_path):
    digest = hashlib.sha256(f"{FOLDER_ID}/{relative_path}".encode()).hexdigest()
    return "local:" + digest


def _doc(relative_path):
    return SourceDocument.objects.get(
        source_type="local_file", external_id=_external_id(relative_path)
    )


def _check(summary, root, secrets=(), caplog=None):
    """모든 결과가 지키는 계약: 분류 등식, 키 뜻, 경로·본문 미노출."""
    counts = summary["counts"]
    assert set(counts) == COUNT_KEYS
    assert counts["scanned"] == sum(counts[k] for k in COUNT_KEYS - {"scanned"})
    assert summary["folder_id"] == FOLDER_ID
    changed = counts["created"] + counts["updated"]
    assert summary["documents_collected"] == len(summary["source_document_ids"]) == changed
    assert summary["versions_created"] == changed
    issues = summary["issues"]
    paths = [i["relative_path"] for i in issues]
    assert paths == sorted(paths)
    assert len(issues) <= 100
    assert summary["limit_reached"] == any(i["reason"] == "scan_limit" for i in issues)
    if not summary["issues_truncated"]:
        assert len(issues) == (
            counts["excluded"] + counts["failed"] + counts["restored_unsupported"]
        )

    dumped = json.dumps(summary, ensure_ascii=False)
    texts = [dumped] + ([caplog.text] if caplog is not None else [])
    for text in texts:
        for leaked in (str(root), os.path.realpath(root), ROOT_NAME, *secrets):
            assert leaked not in text
    return counts


def test_7_first_collect_creates_two_local_documents(root, caplog, llm_calls):
    """완료 기준 7: 두 파일이 신규 2로 저장되고 파일 정체성 규칙을 따른다."""
    caplog.set_level(logging.DEBUG)
    _write(root / "a.md", "# A\n\nALPHA_BODY_1 첫 문단.\n\n둘째 문단.")
    _write(root / "notes" / "b.md", "BETA_BODY_1 본문.")

    summary = _collect()

    counts = _check(summary, root, ["ALPHA_BODY_1", "BETA_BODY_1"], caplog)
    assert counts == {
        "scanned": 2,
        "created": 2,
        "updated": 0,
        "unchanged": 0,
        "restored_unsupported": 0,
        "excluded": 0,
        "failed": 0,
    }
    assert summary["issues"] == []
    assert summary["limit_reached"] is False
    assert summary["issues_truncated"] is False

    a, b = _doc("a.md"), _doc("notes/b.md")
    assert summary["source_document_ids"] == [str(a.id), str(b.id)]
    assert len(a.external_id) == 70
    assert (a.title, b.title) == ("a.md", "notes/b.md")
    assert a.original_url is None and b.original_url is None

    version = SourceVersion.objects.get(document=a)
    assert version.version_no == 1
    assert version.body_md == "# A\n\nALPHA_BODY_1 첫 문단.\n\n둘째 문단."
    assert version.metadata_json == {
        "folder_id": FOLDER_ID,
        "relative_path": "a.md",
        "chunk_count": 3,
    }
    chunks = SourceChunk.objects.filter(source_version=version).order_by("ordinal")
    assert [(c.locator, c.body_text) for c in chunks] == [
        ("p1", "# A"),
        ("p2", "ALPHA_BODY_1 첫 문단."),
        ("p3", "둘째 문단."),
    ]
    assert llm_calls == []


def test_7_relative_path_is_nfc_and_crlf_is_normalized(root):
    """완료 기준 7: macOS가 주는 NFD 이름도 NFC `relative_path`로 같은 문서가 된다."""
    nfc = "한글노트.md"
    _write(root / unicodedata.normalize("NFD", nfc), "줄1\r\n\r\n줄2")

    summary = _collect()

    _check(summary, root)
    assert summary["counts"]["created"] == 1
    doc = _doc(nfc)
    assert doc.title == nfc
    version = SourceVersion.objects.get(document=doc)
    assert version.body_md == "줄1\n\n줄2"
    assert version.metadata_json["relative_path"] == nfc


def test_8_rescan_of_same_files_is_unchanged(root):
    """완료 기준 8: 그대로 다시 가져오면 변경 없음 2이고 버전 행이 늘지 않는다."""
    _write(root / "a.md", "A 본문")
    _write(root / "b.md", "B 본문")
    _check(_collect(), root)
    before = SourceVersion.objects.count()

    summary = _collect()

    counts = _check(summary, root)
    assert (counts["created"], counts["updated"], counts["unchanged"]) == (0, 0, 2)
    assert counts["scanned"] == 2
    assert summary["source_document_ids"] == []
    assert SourceVersion.objects.count() == before


def test_9_modified_file_gets_version_2(root):
    """완료 기준 9: 바뀐 파일은 같은 문서에 version_no=2를 만들고 변경 1로 센다."""
    _write(root / "a.md", "A 첫 내용")
    _write(root / "b.md", "B 본문")
    _collect()
    doc = _doc("a.md")
    _write(root / "a.md", "A 고친 내용 MODIFIED_BODY")

    summary = _collect()

    counts = _check(summary, root, ["MODIFIED_BODY"])
    assert (counts["created"], counts["updated"], counts["unchanged"]) == (0, 1, 1)
    assert summary["source_document_ids"] == [str(doc.id)]
    assert _doc("a.md").id == doc.id
    latest = SourceVersion.objects.filter(document=doc).order_by("-version_no").first()
    assert latest.version_no == 2
    assert latest.body_md == "A 고친 내용 MODIFIED_BODY"


def test_10_restored_content_is_reported_not_saved(root):
    """완료 기준 10: A → B → A의 세 번째는 복원(미지원)이고 최신 B가 유지된다."""
    _write(root / "a.md", "내용 A")
    _collect()
    _write(root / "a.md", "내용 B")
    _collect()
    doc = _doc("a.md")
    _write(root / "a.md", "내용 A")

    summary = _collect()

    counts = _check(summary, root, ["내용 A", "내용 B"])
    assert counts["restored_unsupported"] == 1
    assert counts["unchanged"] == 0 and counts["updated"] == 0
    assert summary["source_document_ids"] == []
    assert summary["issues"] == [
        {
            "relative_path": "a.md",
            "outcome": "restored_unsupported",
            "reason": "restored_unsupported",
        }
    ]
    versions = SourceVersion.objects.filter(document=doc).order_by("version_no")
    assert [(v.version_no, v.body_md) for v in versions] == [(1, "내용 A"), (2, "내용 B")]


def test_11_excluded_and_failed_entries_are_classified(root, tmp_path, caplog, llm_calls):
    """완료 기준 11: 제외·실패 규칙과 사유 코드, 그리고 경로·본문 미노출."""
    caplog.set_level(logging.DEBUG)
    outside = tmp_path / "outside"
    _write(outside / "secret.md", "OUTSIDE_SECRET 바깥 본문")
    _write(outside / "deep.md", "OUTSIDE_DIR_SECRET 바깥 폴더 본문")

    _write(root / "good.md", "GOOD_BODY 수집 대상")
    _write(root / "UPPER.MD", "UPPER_BODY 대문자 확장자")
    _write(root / "edge.md", "e" * MAX_TEXT_BYTES)  # 정확히 1MiB는 받는다
    os.symlink(outside / "secret.md", root / "link.md")
    os.symlink(outside, root / "linkdir")
    os.symlink(root / "good.md", root / "inner_link.md")
    _write(root / ".hidden.md", "HIDDEN_BODY 숨김 파일")
    _write(root / ".x.txt", "HIDDEN_TXT_BODY")
    _write(root / ".hiddendir" / "inside.md", "HIDDEN_DIR_BODY")
    _write(root / "notes" / "a.txt", "TXT_BODY 마크다운 아님")
    _write(root / "big.md", "BIG_BODY" + "b" * MAX_TEXT_BYTES)
    os.mkfifo(root / "pipe.md")
    (root / "bad.md").write_bytes(b"NOT_UTF8_BODY caf\xe9 \xff")
    _write(root / "empty.md", "  \r\n\n\t ")

    summary = _collect()

    secrets = [
        "OUTSIDE_SECRET",
        "OUTSIDE_DIR_SECRET",
        "GOOD_BODY",
        "UPPER_BODY",
        "HIDDEN_BODY",
        "HIDDEN_TXT_BODY",
        "HIDDEN_DIR_BODY",
        "TXT_BODY",
        "BIG_BODY",
        "NOT_UTF8_BODY",
    ]
    counts = _check(summary, root, secrets, caplog)
    # 숨김 디렉터리·디렉터리 링크는 한 항목이고 안은 세지 않는다. 일반 디렉터리는 세지 않는다
    assert counts == {
        "scanned": 14,
        "created": 3,
        "updated": 0,
        "unchanged": 0,
        "restored_unsupported": 0,
        "excluded": 9,
        "failed": 2,
    }
    expected = {
        ".hidden.md": ("excluded", "hidden"),
        ".hiddendir": ("excluded", "hidden"),
        ".x.txt": ("excluded", "hidden"),
        "bad.md": ("failed", "not_utf8"),
        "big.md": ("excluded", "too_large"),
        "empty.md": ("failed", "empty"),
        "inner_link.md": ("excluded", "symlink"),
        "link.md": ("excluded", "symlink"),
        "linkdir": ("excluded", "symlink"),
        "notes/a.txt": ("excluded", "not_markdown"),
        "pipe.md": ("excluded", "not_regular_file"),
    }
    assert summary["issues"] == [
        {"relative_path": path, "outcome": outcome, "reason": reason}
        for path, (outcome, reason) in sorted(expected.items())
    ]
    assert summary["limit_reached"] is False

    titles = set(
        SourceDocument.objects.filter(source_type="local_file").values_list("title", flat=True)
    )
    assert titles == {"good.md", "UPPER.MD", "edge.md"}
    for body in SourceVersion.objects.values_list("body_md", flat=True):
        assert "OUTSIDE" not in body
    assert llm_calls == []


def test_11_read_error_hides_path_and_message(root, caplog):
    """완료 기준 11: 열 수 없는 파일은 실패(read_error)이고 OSError 문구(경로)는 새지 않는다."""
    caplog.set_level(logging.DEBUG)
    _write(root / "ok.md", "읽히는 본문")
    locked = _write(root / "locked.md", "LOCKED_BODY")
    locked.chmod(0o000)
    try:
        summary = _collect()
    finally:
        locked.chmod(0o644)

    counts = _check(summary, root, ["LOCKED_BODY"], caplog)
    assert (counts["created"], counts["failed"]) == (1, 1)
    assert summary["issues"] == [
        {"relative_path": "locked.md", "outcome": "failed", "reason": "read_error"}
    ]


def test_11_save_error_is_isolated_per_file(root, monkeypatch, caplog):
    """완료 기준 11: 한 파일의 저장 예외는 실패(save_error)이고 다른 파일은 계속 저장된다."""
    from collector.ingest import local_folder

    caplog.set_level(logging.DEBUG)
    _write(root / "a.md", "A 본문")
    _write(root / "boom.md", "BOOM_BODY")
    _write(root / "c.md", "C 본문")
    original = local_folder.save_source_version

    def flaky(draft):
        if draft.title == "boom.md":
            raise RuntimeError(f"{root}/boom.md BOOM_BODY 저장 실패")
        return original(draft)

    monkeypatch.setattr(local_folder, "save_source_version", flaky)

    summary = _collect()

    counts = _check(summary, root, ["BOOM_BODY"], caplog)
    assert (counts["created"], counts["failed"]) == (2, 1)
    assert summary["issues"] == [
        {"relative_path": "boom.md", "outcome": "failed", "reason": "save_error"}
    ]
    titles = set(
        SourceDocument.objects.filter(source_type="local_file").values_list("title", flat=True)
    )
    assert titles == {"a.md", "c.md"}


def test_11_issues_are_capped_at_100(root):
    """완료 기준 11: 항목별 사유는 100개까지 싣고 넘치면 issues_truncated다."""
    for i in range(101):
        _write(root / f"n{i:03d}.txt", "txt")

    summary = _collect()

    counts = _check(summary, root)
    assert counts["excluded"] == 101 and counts["scanned"] == 101
    assert len(summary["issues"]) == 100
    assert summary["issues_truncated"] is True
    assert summary["issues"][0] == {
        "relative_path": "n000.txt",
        "outcome": "excluded",
        "reason": "not_markdown",
    }


def test_12_file_count_limit_excludes_the_same_files_every_time(root, settings):
    """완료 기준 12: 개수 상한은 relative_path 순서로 적용되고 다시 해도 같은 파일이 빠진다."""
    settings.LOCAL_SOURCE_MAX_FILES = 2
    for name in ("d.md", "b.md", "c.md", "a.md"):
        _write(root / name, f"{name} 본문")
    _write(root / "note.txt", "제외되는 비 md는 상한에 세지 않는다")

    for expected_new in (2, 0):
        summary = _collect()
        counts = _check(summary, root)
        assert counts["created"] == expected_new
        assert counts["created"] + counts["unchanged"] == 2
        assert counts["excluded"] == 3
        assert summary["limit_reached"] is True
        assert [i for i in summary["issues"] if i["reason"] == "scan_limit"] == [
            {"relative_path": "c.md", "outcome": "excluded", "reason": "scan_limit"},
            {"relative_path": "d.md", "outcome": "excluded", "reason": "scan_limit"},
        ]
    titles = set(
        SourceDocument.objects.filter(source_type="local_file").values_list("title", flat=True)
    )
    assert titles == {"a.md", "b.md"}


def test_12_total_bytes_limit_excludes_everything_after_first_overflow(root, settings):
    """완료 기준 12: 합계 상한을 처음 넘는 파일부터 뒤는 작아도 모두 제외한다."""
    settings.LOCAL_SOURCE_MAX_TOTAL_BYTES = 25
    _write(root / "a.md", "a" * 10)
    _write(root / "b.md", "b" * 10)
    _write(root / "c.md", "c" * 10)
    _write(root / "d.md", "d")

    summary = _collect()

    counts = _check(summary, root)
    assert (counts["created"], counts["excluded"]) == (2, 2)
    assert summary["limit_reached"] is True
    assert summary["issues"] == [
        {"relative_path": "c.md", "outcome": "excluded", "reason": "scan_limit"},
        {"relative_path": "d.md", "outcome": "excluded", "reason": "scan_limit"},
    ]


def test_13_collect_makes_no_compile_job_and_no_llm_call(root, llm_calls):
    """완료 기준 13: 가져오기는 컴파일 Job을 만들지 않고 LLM·임베딩을 부르지 않는다."""
    _write(root / "a.md", "# 제목\n\n본문 문단.")
    _write(root / "b.md", "다른 본문.")

    summary = _collect()

    _check(summary, root)
    assert summary["counts"]["created"] == 2
    assert llm_calls == []
    assert not Job.objects.filter(job_type=Job.JobType.COMPILE).exists()


class _RenamedEntry:
    """이름만 바꾼 DirEntry. 나머지(경로, 종류, stat)는 디스크의 실제 항목을 따른다."""

    def __init__(self, entry, name):
        self._entry = entry
        self.name = name

    def __getattr__(self, attr):
        return getattr(self._entry, attr)


def test_21_non_utf8_names_are_excluded_before_reading(root, monkeypatch, caplog, llm_calls):
    """완료 기준 21: UTF-8이 아닌 이름은 읽기 전에 제외(invalid_name)하고 U+FFFD로 싣는다.

    macOS(APFS)는 그런 이름의 파일을 만들 수 없어서, Linux의 `os.scandir`가 주는 모양
    (`surrogateescape`로 디코딩된 이름)으로 디스크의 정상 이름을 바꿔 보인다.
    """
    caplog.set_level(logging.DEBUG)
    _write(root / "good.md", "GOOD_BODY 수집 대상")
    _write(root / "bad_file.md", "BAD_FILE_BODY 이름이 깨진 파일")
    _write(root / "hidden_bad.md", "HIDDEN_BAD_BODY 점으로 시작하는 깨진 이름")
    _write(root / "bad_dir" / "inner.md", "INNER_BODY 깨진 이름 디렉터리 안")
    _write(root / "notes" / "nested_bad.md", "NESTED_BODY 하위 폴더의 깨진 이름")
    renamed = {
        "bad_file.md": "bad\udcff.md",
        "hidden_bad.md": ".h\udcfd.md",  # 규칙 2가 숨김(3)보다 먼저다
        "bad_dir": "dir\udcfe",
        "nested_bad.md": "n\udcfc.md",
    }
    real_scandir = os.scandir

    @contextlib.contextmanager
    def scandir(path):
        with real_scandir(path) as entries:
            yield [_RenamedEntry(e, renamed[e.name]) if e.name in renamed else e for e in entries]

    from collector.ingest import local_folder

    monkeypatch.setattr(local_folder.os, "scandir", scandir)

    summary = _collect()

    secrets = ["BAD_FILE_BODY", "HIDDEN_BAD_BODY", "INNER_BODY", "NESTED_BODY"]
    counts = _check(summary, root, secrets, caplog)
    # 깨진 이름의 디렉터리는 한 항목이고 안의 inner.md는 세지 않는다
    assert counts == {
        "scanned": 5,
        "created": 1,
        "updated": 0,
        "unchanged": 0,
        "restored_unsupported": 0,
        "excluded": 4,
        "failed": 0,
    }
    assert summary["issues"] == [
        {"relative_path": path, "outcome": "excluded", "reason": "invalid_name"}
        for path in (".h\ufffd.md", "bad\ufffd.md", "dir\ufffd", "notes/n\ufffd.md")
    ]
    titles = set(
        SourceDocument.objects.filter(source_type="local_file").values_list("title", flat=True)
    )
    assert titles == {"good.md"}
    assert llm_calls == []
    # 가져오기 Job이 succeeded로 끝나려면 결과를 그대로 저장할 수 있어야 한다
    job = Job.objects.create(
        job_type=Job.JobType.COLLECT,
        input_hash="0" * 64,
        status=Job.Status.SUCCEEDED,
        result_summary=summary,
    )
    job.refresh_from_db()
    assert job.result_summary == summary


@pytest.mark.parametrize(
    ("grown", "created", "excluded"),
    [("aaa", ["a.md"], ["b.md"]), ("aaaaa", [], ["a.md", "b.md"])],
)
def test_12_total_limit_counts_bytes_actually_read(
    root, settings, monkeypatch, grown, created, excluded
):
    """완료 기준 12: 훑은 뒤 커진 파일도 실제로 읽은 바이트로 합계 상한을 적용한다(리뷰 1회차)."""
    from collector.ingest import local_folder

    settings.LOCAL_SOURCE_MAX_TOTAL_BYTES = 4
    a = _write(root / "a.md", "a")
    _write(root / "b.md", "bb")
    walk = local_folder._walk

    def walk_then_grow(*args):
        walk(*args)
        a.write_text(grown, encoding="utf-8")

    monkeypatch.setattr(local_folder, "_walk", walk_then_grow)

    summary = _collect()

    counts = _check(summary, root)
    assert (counts["created"], counts["excluded"]) == (len(created), len(excluded))
    assert summary["limit_reached"] is True
    assert [i["relative_path"] for i in summary["issues"]] == excluded
    assert {i["reason"] for i in summary["issues"]} == {"scan_limit"}
    stored = sum(
        len(body.encode()) for body in SourceVersion.objects.values_list("body_md", flat=True)
    )
    assert stored <= 4


NFC_NAME = "é.md"  # é.md (NFC)
NFD_NAME = "é.md"  # é.md (NFD)


@pytest.fixture
def nfc_twins(root, monkeypatch):
    """디스크의 nfc.md·nfd.md를 NFC·NFD 이름으로 바꿔 보인다.

    macOS(APFS)는 정규화만 다른 두 이름을 한 폴더에 둘 수 없어서, Linux의 `os.scandir`가
    주는 모양으로 바꿔 보인다. 파일을 만드는 것은 각 테스트가 한다.
    """
    renamed = {"nfc.md": NFC_NAME, "nfd.md": NFD_NAME}
    real_scandir = os.scandir

    @contextlib.contextmanager
    def scandir(path):
        with real_scandir(path) as entries:
            yield [_RenamedEntry(e, renamed[e.name]) if e.name in renamed else e for e in entries]

    from collector.ingest import local_folder

    monkeypatch.setattr(local_folder.os, "scandir", scandir)
    return root


CONFLICT = {"relative_path": NFC_NAME, "outcome": "excluded", "reason": "name_conflict"}


def test_22_nfc_twins_are_all_excluded(nfc_twins, caplog, llm_calls):
    """완료 기준 22: NFC 상대 경로가 같은 두 파일은 모두 제외(name_conflict)하고 저장하지 않는다."""
    caplog.set_level(logging.DEBUG)
    _write(nfc_twins / "nfc.md", "NFC_BODY")
    _write(nfc_twins / "nfd.md", "NFD_BODY")

    summary = _collect()

    counts = _check(summary, nfc_twins, ["NFC_BODY", "NFD_BODY"], caplog)
    assert counts == {
        "scanned": 2,
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "restored_unsupported": 0,
        "excluded": 2,
        "failed": 0,
    }
    assert summary["issues"] == [CONFLICT, CONFLICT]
    assert summary["limit_reached"] is False
    assert not SourceDocument.objects.filter(source_type="local_file").exists()
    assert llm_calls == []


def test_22_nfc_twins_leave_collected_document_alone(nfc_twins):
    """완료 기준 22: 이미 수집된 같은 경로의 문서·버전은 그대로이고, 다시 가져와도 결과가 같다."""
    _write(nfc_twins / "nfc.md", "먼저 수집된 본문")
    _check(_collect(), nfc_twins)
    doc = _doc(NFC_NAME)
    before = list(SourceVersion.objects.values_list("id", "document_id", "version_no", "body_md"))
    _write(nfc_twins / "nfd.md", "나중에 생긴 쌍둥이 본문")

    summaries = [_collect(), _collect()]

    assert summaries[0] == summaries[1]
    counts = _check(summaries[0], nfc_twins)
    assert (counts["scanned"], counts["excluded"]) == (2, 2)
    assert counts["restored_unsupported"] == counts["updated"] == counts["unchanged"] == 0
    assert summaries[0]["issues"] == [CONFLICT, CONFLICT]
    assert list(SourceDocument.objects.filter(source_type="local_file")) == [doc]
    after = list(SourceVersion.objects.values_list("id", "document_id", "version_no", "body_md"))
    assert after == before


def test_22_name_conflict_is_judged_before_scan_limit(nfc_twins, settings):
    """완료 기준 22: 충돌로 제외된 파일은 개수 상한에 세지 않는다(규칙 7이 8보다 먼저)."""
    settings.LOCAL_SOURCE_MAX_FILES = 1
    _write(nfc_twins / "nfc.md", "NFC 본문")
    _write(nfc_twins / "nfd.md", "NFD 본문")
    _write(nfc_twins / "z.md", "Z 본문")

    summary = _collect()

    counts = _check(summary, nfc_twins)
    assert (counts["created"], counts["excluded"]) == (1, 2)
    assert summary["limit_reached"] is False
    assert summary["issues"] == [CONFLICT, CONFLICT]
    assert _doc("z.md").title == "z.md"
