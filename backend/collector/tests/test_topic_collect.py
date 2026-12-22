"""M10-1 관심 토픽 수집: arXiv·뉴스·RSS 결정론적 피드로 멱등성·부분 실패·`.md` 사본 수렴을 검증한다.

모든 수집 결과는 `_collect()`가 두 등식을 확인한다.
- 토픽마다 `entries == sum(ENTRY_OUTCOMES)` (입력 항목이 빠짐없이 한 결과로 분류됨)
- `sum(FILE_OUTCOMES) ==` 숨기지 않은 `topic_auto` 원문 수 (모든 원문이 파일 대조를 거침)
실패를 주입한 뒤에는 고치고 다시 수집해 `_assert_converged()`(파일 = DB 최신 버전, 고아·임시
파일 0건)로 수렴을 확인한다.
"""

from __future__ import annotations

import codecs
import errno
import os
import unicodedata
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from types import SimpleNamespace
from xml.sax.saxutils import escape

import pytest
from django.db import DatabaseError
from django.db.models import QuerySet
from django.utils import timezone
from rest_framework.test import APIClient

from collector.exceptions import SourceFetchError
from collector.ingest.security import FetchedResource
from collector.models import SourceDocument, SourceVersion, Topic
from collector.tests.test_storage_and_api import _wait_job
from collector.topic import services
from wiki.models import Job

RSS_URL = "https://blog.example.com/feed.xml"
SHARED_LINK = "https://blog.example.com/posts/rag-intro"
CHUNKING_LINK = "https://blog.example.com/posts/chunking"
BLOG = "https://blog.example.com/posts"
NEWS_LONG_LINK = "https://news.google.com/rss/articles/CBMi" + "a" * 300 + "?oc=5"
PUB = "Mon, 21 Dec 2026 09:00:00 GMT"


class Crash(BaseException):
    """프로세스 강제 종료를 흉내 낸다. `except Exception` 정리 코드를 거치지 않고 빠져나간다."""


def _item(link=None, title=None, desc=None, pub=PUB, guid=None):
    parts = []
    if title is not None:
        parts.append(f"<title>{escape(title)}</title>")
    if link is not None:
        parts.append(f"<link>{escape(link)}</link>")
    if guid is not None:
        parts.append(f"<guid>{escape(guid)}</guid>")
    if pub is not None:
        parts.append(f"<pubDate>{pub}</pubDate>")
    if desc is not None:
        parts.append(f"<description>{escape(desc)}</description>")
    return "<item>" + "".join(parts) + "</item>"


def _rss(*items, encoding="utf-8", bom=False) -> bytes:
    text = (
        f'<?xml version="1.0" encoding="{encoding}"?>\n'
        '<rss version="2.0"><channel><title>feed</title>' + "".join(items) + "</channel></rss>"
    )
    data = text.encode(encoding)
    return codecs.BOM_UTF8 + data if bom else data


def _entry(arxiv_id, title, summary, *, updated="2026-12-21T09:00:00Z", published=None):
    published = published or updated
    return (
        f"<entry><id>http://arxiv.org/abs/{arxiv_id}</id>"
        f"<updated>{updated}</updated><published>{published}</published>"
        f"<title>{escape(title)}</title><summary>{escape(summary)}</summary>"
        "<author><name>Ada Kim</name></author><author><name>Bo Lee</name></author>"
        f'<link href="http://arxiv.org/abs/{arxiv_id}" rel="alternate" type="text/html"/>'
        "</entry>"
    )


def _atom(*entries) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom"><title>arXiv</title>'
        + "".join(entries)
        + "</feed>"
    ).encode("utf-8")


ARXIV_FEED = _atom(
    _entry("2412.00001v1", "Retrieval  Augmented\n  Generation Survey", "We survey RAG.\n  Twice."),
    _entry(
        "2412.00002v2", "Chunking for RAG", "Chunk size matters.", published="2026-12-01T00:00:00Z"
    ),
)
NEWS_FEED = _rss(
    _item(
        NEWS_LONG_LINK,
        "RAG 도입 사례 - 테크뉴스",
        '<a href="x">RAG 도입 사례</a>&nbsp;<font>테크뉴스</font>',
    ),
    _item(SHARED_LINK, "RAG 입문", "검색 증강 생성 입문"),
)
RSS_FEED = _rss(
    _item(SHARED_LINK, "RAG 입문", "검색 증강 생성 입문"),
    _item(CHUNKING_LINK, "청킹 전략", "문단 단위로 자릅니다."),
)


class FakeFeeds:
    """URL 앞부분으로 피드 바이트(또는 예외)를 돌려주는 `safe_fetch_bytes` 대역."""

    def __init__(self):
        self.payloads = {
            services.ARXIV_API_URL: ARXIV_FEED,
            services.NEWS_RSS_URL: NEWS_FEED,
            RSS_URL: RSS_FEED,
        }
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append(url)
        for prefix, payload in self.payloads.items():
            if url.startswith(prefix):
                if isinstance(payload, BaseException):
                    raise payload
                return FetchedResource(url=url, content=payload, content_type="application/xml")
        raise SourceFetchError()


@pytest.fixture(autouse=True)
def feeds(monkeypatch):
    # 실패 주입은 MonkeyPatch.context()로 따로 건다. 이 대역이 풀려 실제 피드로 나가지 않게 한다
    fake = FakeFeeds()
    monkeypatch.setattr(services, "safe_fetch_bytes", fake)
    return fake


@pytest.fixture
def root(settings, tmp_path):
    path = tmp_path / "topics"
    settings.TOPIC_MARKDOWN_ROOT = str(path)
    return path


@pytest.fixture
def topics(db):
    base = datetime(2026, 12, 1, tzinfo=UTC)
    made = [
        Topic.objects.create(keyword="retrieval augmented generation", channel="arxiv"),
        Topic.objects.create(keyword="RAG", channel="news"),
        Topic.objects.create(keyword="Example blog", channel="rss", feed_url=RSS_URL),
    ]
    # 같은 글을 여러 토픽이 찾으면 먼저 수집한 토픽이 원문에 붙는다. 순서를 고정한다
    for minute, topic in enumerate(made):
        Topic.objects.filter(pk=topic.pk).update(created_at=base + timedelta(minutes=minute))
    return SimpleNamespace(arxiv=made[0], news=made[1], blog=made[2])


def _live_docs():
    return SourceDocument.objects.filter(source_type="topic_auto", archived_at__isnull=True)


def _collect(**kwargs) -> dict:
    summary = services.collect_active_topics(**kwargs)
    for report in summary["topics"]:
        assert report["entries"] == sum(report[k] for k in services.ENTRY_OUTCOMES), report
    files = summary["files"]
    assert sum(files[k] for k in services.FILE_OUTCOMES) == _live_docs().count(), files
    return summary


def _report(summary, topic) -> dict:
    return next(r for r in summary["topics"] if r["topic_id"] == str(topic.pk))


def _counts(report, *keys):
    return {key: report[key] for key in keys}


def _db():
    return (
        SourceDocument.objects.filter(source_type="topic_auto").count(),
        SourceVersion.objects.filter(document__source_type="topic_auto").count(),
    )


def _path(root, document: SourceDocument):
    first = SourceVersion.objects.filter(document=document).order_by("version_no").first()
    return root / services.markdown_name(first.metadata_json["title"], document.external_id)


def _assert_converged(root):
    """파일 = 숨기지 않은 원문마다 최신 버전 본문(바이트 그대로), 그 밖의 파일 0건."""
    expected = set()
    for document in _live_docs():
        latest = SourceVersion.objects.filter(document=document).order_by("-version_no").first()
        path = _path(root, document)
        assert path.read_bytes() == latest.body_md.encode("utf-8"), document.title
        expected.add(path.name)
    assert {p.name for p in root.iterdir()} == expected


def _document(external_id) -> SourceDocument:
    return SourceDocument.objects.get(source_type="topic_auto", external_id=external_id)


# 1. 같은 피드를 그대로 다시 수집 ------------------------------------------------------------


def test_first_run_ingests_three_channels_and_writes_one_file_per_article(feeds, root, topics):
    summary = _collect()

    keys = ("entries", "created", "updated", "unchanged", "failed")
    assert _counts(_report(summary, topics.arxiv), *keys) == {
        "entries": 2, "created": 2, "updated": 0, "unchanged": 0, "failed": 0,
    }  # fmt: skip
    assert _counts(_report(summary, topics.news), *keys) == {
        "entries": 2, "created": 2, "updated": 0, "unchanged": 0, "failed": 0,
    }  # fmt: skip
    # 2. 뉴스가 먼저 만든 같은 글을 RSS 토픽은 변경 없음으로 센다
    assert _counts(_report(summary, topics.blog), *keys) == {
        "entries": 2, "created": 1, "updated": 0, "unchanged": 1, "failed": 0,
    }  # fmt: skip
    assert _db() == (5, 5)  # 입력 6건, 고유 글 5건
    assert summary["documents_collected"] == 5
    assert summary["versions_created"] == 5
    assert summary["topics_failed"] == []
    assert summary["files"] == {
        "created": 5, "updated": 0, "unchanged": 0, "modified": 0, "failed": 0,
        "orphaned": 0, "stale_tmp_removed": 0,
    }  # fmt: skip
    shared = _document(SHARED_LINK)
    assert shared.topic_id == topics.news.pk
    long_news = SourceDocument.objects.get(original_url=NEWS_LONG_LINK)
    assert long_news.external_id.startswith("sha256:")
    paper = _document("arxiv:2412.00001")
    assert paper.title == "Retrieval Augmented Generation Survey"
    assert paper.original_url == "https://arxiv.org/abs/2412.00001"
    body = SourceVersion.objects.get(document=paper).body_md
    assert body == (
        "# Retrieval Augmented Generation Survey\n\n"
        "- 원문: https://arxiv.org/abs/2412.00001\n- 발행: 2026-12-21\n- 저자: Ada Kim, Bo Lee\n\n"
        "We survey RAG. Twice.\n"
    )
    assert "<a" not in SourceVersion.objects.get(document=long_news).body_md
    _assert_converged(root)


def test_repeated_identical_feeds_create_nothing_and_rewrite_no_file(feeds, root, topics):
    _collect()
    mtimes = {p.name: p.stat().st_mtime_ns for p in root.iterdir()}

    again = _collect()

    assert [r["unchanged"] for r in again["topics"]] == [2, 2, 2]
    assert [r["created"] + r["updated"] for r in again["topics"]] == [0, 0, 0]
    assert again["versions_created"] == 0
    assert again["files"]["unchanged"] == 5
    assert again["files"]["created"] + again["files"]["updated"] == 0
    assert {p.name: p.stat().st_mtime_ns for p in root.iterdir()} == mtimes
    assert _db() == (5, 5)


# 2. 여러 토픽이 같은 글을 찾음 ---------------------------------------------------------------


def test_same_article_through_two_topics_in_either_order_is_one_document(feeds, root, topics):
    # 실제 피드(GeekNews)처럼 RSS 쪽만 추적 파라미터를 붙여도 같은 글·같은 본문이어야 한다
    feeds.payloads[RSS_URL] = _rss(
        _item(
            SHARED_LINK + "?utm_source=geeknews&utm_medium=rss", "RAG 입문", "검색 증강 생성 입문"
        ),
        _item(CHUNKING_LINK, "청킹 전략", "문단 단위로 자릅니다."),
    )
    first = _collect(topic_ids=[topics.blog.pk])
    second = _collect(topic_ids=[topics.news.pk])

    assert _report(first, topics.blog)["created"] == 2
    assert _report(second, topics.news)["unchanged"] == 1
    assert _report(second, topics.news)["created"] == 1
    assert SourceDocument.objects.filter(external_id=SHARED_LINK).count() == 1
    assert SourceVersion.objects.filter(document__external_id=SHARED_LINK).count() == 1
    assert _document(SHARED_LINK).topic_id == topics.blog.pk
    assert _document(SHARED_LINK).original_url == SHARED_LINK
    _assert_converged(root)


def test_same_link_with_other_summaries_counts_every_version_and_then_settles(feeds, root, topics):
    # 뉴스와 블로그가 같은 글을 다른 요약으로 실으면 나중 토픽이 v2를 한 번 만들고 그 뒤는 그대로
    feeds.payloads[RSS_URL] = _rss(_item(SHARED_LINK, "RAG 입문", "블로그가 쓴 다른 요약"))

    first = _collect(topic_ids=[topics.news.pk, topics.blog.pk])

    assert _report(first, topics.news)["created"] == 2
    assert _report(first, topics.blog)["updated"] == 1
    assert _db() == (2, 3)
    assert (first["documents_collected"], first["versions_created"]) == (2, 3)

    again = _collect(topic_ids=[topics.news.pk, topics.blog.pk])
    assert again["versions_created"] == 0
    assert [r["unchanged"] for r in again["topics"]] == [2, 1]
    assert _db() == (2, 3)
    _assert_converged(root)


# 3. 같은 URL의 내용이 바뀜 ------------------------------------------------------------------


def test_changed_content_at_known_url_adds_version_even_if_dated_before_watermark(
    feeds, root, topics
):
    _collect()
    v1 = SourceVersion.objects.get(document=_document(CHUNKING_LINK))
    feeds.payloads[RSS_URL] = _rss(
        _item(SHARED_LINK, "RAG 입문", "검색 증강 생성 입문"),
        _item(CHUNKING_LINK, "청킹 전략", "문단 단위로 자르고 겹침을 둡니다."),
    )
    Topic.objects.filter(pk=topics.blog.pk).update(
        last_collected_at=datetime(2030, 1, 1, tzinfo=UTC)
    )

    changed = _collect(topic_ids=[topics.blog.pk])

    assert _counts(_report(changed, topics.blog), "updated", "unchanged", "old") == {
        "updated": 1,
        "unchanged": 1,
        "old": 0,
    }
    versions = SourceVersion.objects.filter(document=v1.document).order_by("version_no")
    assert [v.version_no for v in versions] == [1, 2]
    assert versions[0].body_md == v1.body_md  # 불변: 이전 버전은 그대로
    assert changed["files"]["updated"] == 1
    _assert_converged(root)

    # 한계: 예전 본문으로 되돌아가면 같은 해시의 버전이 이미 있어 새 버전을 만들지 않는다
    feeds.payloads[RSS_URL] = RSS_FEED
    reverted = _collect(topic_ids=[topics.blog.pk])
    assert _report(reverted, topics.blog)["unchanged"] == 2
    assert versions.count() == 2
    _assert_converged(root)  # 파일은 DB 최신(v2)을 따른다


# 4. 깨진 XML · 빠진 필드 · 인코딩 차이 ------------------------------------------------------


def test_malformed_xml_fails_only_that_topic_and_keeps_its_watermark(feeds, root, topics):
    feeds.payloads[services.NEWS_RSS_URL] = b"<rss><channel><item><title>cut"

    summary = _collect()

    news = _report(summary, topics.news)
    assert (news["status"], news["error_code"], news["entries"]) == (
        "failed",
        "FEED_PARSE_ERROR",
        0,
    )
    assert summary["topics_failed"] == [str(topics.news.pk)]
    topics.news.refresh_from_db()
    assert topics.news.last_collected_at is None
    assert _db() == (4, 4)
    _assert_converged(root)

    feeds.payloads[services.NEWS_RSS_URL] = NEWS_FEED
    retry = _collect()
    assert _counts(_report(retry, topics.news), "created", "unchanged") == {
        "created": 1,
        "unchanged": 1,
    }
    assert _db() == (5, 5)
    _assert_converged(root)


def test_entries_missing_fields_are_classified_not_dropped(feeds, root, topics):
    feeds.payloads[RSS_URL] = _rss(
        _item(title="링크 없음", desc="본문"),
        _item("ftp://blog.example.com/a", "ftp 링크"),
        _item("javascript:alert(1)", "스크립트 링크"),
        _item(guid="https://blog.example.com/posts/guid-only", title="guid만"),
        _item("https://blog.example.com/posts/no-title", desc="제목 없음 본문"),
        _item("https://blog.example.com/posts/no-date", "날짜 없음", pub=None),
        _item("https://blog.example.com/posts/no-desc", "본문 없음"),
        _item("https://blog.example.com/posts/bad-date", "날짜 깨짐", pub="not a date"),
    )

    report = _report(_collect(topic_ids=[topics.blog.pk]), topics.blog)

    assert _counts(report, "entries", "invalid", "created") == {
        "entries": 8,
        "invalid": 3,
        "created": 5,
    }
    untitled = _document("https://blog.example.com/posts/no-title")
    assert untitled.title == "https://blog.example.com/posts/no-title"
    undated = SourceVersion.objects.get(
        document=_document("https://blog.example.com/posts/no-date")
    )
    assert "- 발행:" not in undated.body_md
    assert undated.metadata_json["published_at"] is None
    empty = SourceVersion.objects.get(document=_document("https://blog.example.com/posts/no-desc"))
    assert (
        empty.body_md
        == "# 본문 없음\n\n- 원문: https://blog.example.com/posts/no-desc\n- 발행: 2026-12-21\n"
    )
    _assert_converged(root)


@pytest.mark.parametrize(
    "payload",
    [
        _rss(_item(SHARED_LINK, "RAG 입문 한글", "검색 증강 생성 입문"), encoding="euc-kr"),
        _rss(_item(SHARED_LINK, "RAG 입문 한글", "검색 증강 생성 입문"), encoding="utf-16"),
        _rss(_item(SHARED_LINK, "RAG 입문 한글", "검색 증강 생성 입문"), bom=True),
        _rss(
            _item(
                SHARED_LINK,
                unicodedata.normalize("NFD", "RAG  입문\n한글"),
                "<p>검색   증강 생성 입문</p>",
            )
        ),
    ],
    ids=["euc-kr", "utf-16", "utf-8-bom", "nfd-html-whitespace"],
)
def test_same_article_in_other_encodings_hashes_the_same(feeds, root, topics, payload):
    feeds.payloads[RSS_URL] = _rss(_item(SHARED_LINK, "RAG 입문 한글", "검색 증강 생성 입문"))
    _collect(topic_ids=[topics.blog.pk])

    feeds.payloads[RSS_URL] = payload
    report = _report(_collect(topic_ids=[topics.blog.pk]), topics.blog)

    assert _counts(report, "status", "unchanged", "updated") == {
        "status": "succeeded",
        "unchanged": 1,
        "updated": 0,
    }
    assert _db() == (1, 1)
    _assert_converged(root)


def test_latin1_and_undecodable_feeds(feeds, root, topics):
    feeds.payloads[RSS_URL] = _rss(
        _item(CHUNKING_LINK, "café crème", "déjà vu"), encoding="iso-8859-1"
    )
    report = _report(_collect(topic_ids=[topics.blog.pk]), topics.blog)
    assert report["created"] == 1
    assert _document(CHUNKING_LINK).title == "café crème"

    feeds.payloads[RSS_URL] = b'<?xml version="1.0" encoding="euc-kr"?><rss>\xff\xfe\xfd</rss>'
    broken = _report(_collect(topic_ids=[topics.blog.pk]), topics.blog)
    assert (broken["status"], broken["error_code"]) == ("failed", "FEED_PARSE_ERROR")

    feeds.payloads[RSS_URL] = b"<html><body>not a feed</body></html>"
    html = _report(_collect(topic_ids=[topics.blog.pk]), topics.blog)
    assert (html["status"], html["error_code"]) == ("failed", "FEED_PARSE_ERROR")


def test_angle_brackets_in_plain_text_are_kept_and_only_html_is_stripped(feeds, root, topics):
    feeds.payloads[services.ARXIV_API_URL] = _atom(
        _entry("2412.00009v1", "Bounds for $p<q$ in Vec<T>", "We show $x<y$ and $a>b$ hold.")
    )
    feeds.payloads[RSS_URL] = _rss(
        _item(CHUNKING_LINK, "Rust Vec<T> internals", "<p>Vec&lt;T&gt; 는 <b>힙</b>에 둡니다.</p>")
    )
    _collect(topic_ids=[topics.arxiv.pk, topics.blog.pk])

    paper = _document("arxiv:2412.00009")
    assert paper.title == "Bounds for $p<q$ in Vec<T>"
    assert "\nWe show $x<y$ and $a>b$ hold.\n" in SourceVersion.objects.get(document=paper).body_md
    post = _document(CHUNKING_LINK)
    assert post.title == "Rust Vec<T> internals"
    assert SourceVersion.objects.get(document=post).body_md.endswith("\nVec<T> 는 힙 에 둡니다.\n")

    # Atom은 type="html"일 때만 HTML이다
    feeds.payloads[RSS_URL] = (
        '<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom">'
        f'<entry><title>Atom html</title><link href="{BLOG}/atom"/>'
        "<updated>2026-12-21T09:00:00Z</updated>"
        '<summary type="html">&lt;p&gt;a &amp;lt; b&lt;/p&gt;</summary></entry></feed>'
    ).encode()
    _collect(topic_ids=[topics.blog.pk])
    assert SourceVersion.objects.get(document=_document(f"{BLOG}/atom")).body_md.endswith(
        "\na < b\n"
    )
    _assert_converged(root)


# 5. 한 피드 안의 중복 항목 -----------------------------------------------------------------


def test_duplicate_entries_within_one_feed_keep_the_first(feeds, root, topics):
    feeds.payloads[RSS_URL] = _rss(
        _item(SHARED_LINK, "RAG 입문", "첫 항목"),
        _item("HTTPS://BLOG.EXAMPLE.COM/posts/rag-intro#comments", "RAG 입문", "두 번째 항목"),
        _item(SHARED_LINK + "?utm_source=rss&utm_medium=feed", "RAG 입문", "세 번째 항목"),
    )
    feeds.payloads[services.ARXIV_API_URL] = _atom(
        _entry("2412.00001v2", "Survey v2", "Newer revision.", updated="2026-12-21T10:00:00Z"),
        _entry("2412.00001v1", "Survey v1", "Older revision.", updated="2026-12-20T10:00:00Z"),
    )

    summary = _collect(topic_ids=[topics.blog.pk, topics.arxiv.pk])

    assert _counts(_report(summary, topics.blog), "entries", "duplicate", "created") == {
        "entries": 3,
        "duplicate": 2,
        "created": 1,
    }
    assert _counts(_report(summary, topics.arxiv), "entries", "duplicate", "created") == {
        "entries": 2,
        "duplicate": 1,
        "created": 1,
    }
    assert "첫 항목" in SourceVersion.objects.get(document__external_id=SHARED_LINK).body_md
    assert (
        "Newer revision."
        in SourceVersion.objects.get(document__external_id="arxiv:2412.00001").body_md
    )
    _assert_converged(root)


# 6. 한 채널만 실패 -------------------------------------------------------------------------


def test_one_channel_failing_leaves_other_channels_and_watermarks_correct(feeds, root, topics):
    feeds.payloads[services.ARXIV_API_URL] = SourceFetchError()
    before = timezone.now()

    summary = _collect()

    after = timezone.now()
    arxiv = _report(summary, topics.arxiv)
    assert (arxiv["status"], arxiv["error_code"]) == ("failed", "SOURCE_FETCH_ERROR")
    assert summary["topics_failed"] == [str(topics.arxiv.pk)]
    for topic in (topics.arxiv, topics.news, topics.blog):
        topic.refresh_from_db()
    assert topics.arxiv.last_collected_at is None
    assert before <= topics.news.last_collected_at <= after
    assert before <= topics.blog.last_collected_at <= after
    assert _db() == (3, 3)
    _assert_converged(root)

    feeds.payloads[services.ARXIV_API_URL] = ARXIV_FEED
    retry = _collect()
    assert _report(retry, topics.arxiv)["created"] == 2
    assert [r["status"] for r in retry["topics"]] == ["succeeded"] * 3
    assert _db() == (5, 5)
    _assert_converged(root)


# 7. 파일 시스템 권한 · 디스크 쓰기 실패 -----------------------------------------------------


def test_unusable_markdown_folder_fails_files_only_then_converges(feeds, root, topics):
    root.write_text("이 자리에 파일이 있어 폴더를 만들 수 없다", encoding="utf-8")

    summary = _collect()

    assert summary["files"]["failed"] == 5
    assert summary["topics_failed"] == []  # 파일은 DB 사본이라 워터마크를 막지 않는다
    assert all(t.last_collected_at for t in Topic.objects.all())
    assert _db() == (5, 5)

    root.unlink()
    retry = _collect()
    assert retry["files"]["created"] == 5
    assert retry["versions_created"] == 0
    _assert_converged(root)


def test_directory_in_place_of_one_file_fails_that_file_only(feeds, root, topics):
    blocked = root / services.markdown_name("청킹 전략", CHUNKING_LINK)
    blocked.mkdir(parents=True)

    summary = _collect()

    assert _counts(summary["files"], "created", "failed") == {"created": 4, "failed": 1}
    blocked.rmdir()
    retry = _collect()
    assert _counts(retry["files"], "created", "unchanged") == {"created": 1, "unchanged": 4}
    _assert_converged(root)


@pytest.mark.parametrize(
    ("target", "error"),
    [
        ("fsync", OSError(errno.ENOSPC, "No space left on device")),
        ("replace", PermissionError(errno.EACCES, "Permission denied")),
    ],
)
def test_disk_full_or_permission_denied_cleans_temp_file_and_retries(
    feeds, root, topics, target, error
):
    real = getattr(os, target)
    calls = []

    def failing(*args):
        calls.append(args)
        if len(calls) == 1:
            raise error
        return real(*args)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(services.os, target, failing)
        summary = _collect()

    assert _counts(summary["files"], "created", "failed") == {"created": 4, "failed": 1}
    assert not [p for p in root.iterdir() if p.name.endswith(services.TMP_SUFFIX)]
    retry = _collect()
    assert _counts(retry["files"], "created", "unchanged", "stale_tmp_removed") == {
        "created": 1,
        "unchanged": 4,
        "stale_tmp_removed": 0,
    }
    _assert_converged(root)


# 8. 파일 생성 전후의 DB 실패 --------------------------------------------------------------


def test_db_failure_before_file_creation_leaves_no_file_and_holds_watermark(feeds, root, topics):
    real_save = services.save_source_version

    def save(draft):
        if draft.external_id == CHUNKING_LINK:
            raise DatabaseError("disk I/O error")
        return real_save(draft)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(services, "save_source_version", save)
        summary = _collect()

    blog = _report(summary, topics.blog)
    assert _counts(blog, "status", "error_code", "failed", "unchanged") == {
        "status": "failed",
        "error_code": "ENTRY_SAVE_FAILED",
        "failed": 1,
        "unchanged": 1,
    }
    topics.blog.refresh_from_db()
    assert topics.blog.last_collected_at is None
    assert not SourceDocument.objects.filter(external_id=CHUNKING_LINK).exists()
    _assert_converged(root)  # DB에 없는 글의 파일은 없다

    retry = _collect()
    assert _counts(_report(retry, topics.blog), "status", "created", "unchanged") == {
        "status": "succeeded",
        "created": 1,
        "unchanged": 1,
    }
    topics.blog.refresh_from_db()
    assert topics.blog.last_collected_at is not None
    _assert_converged(root)


def test_db_failure_after_file_creation_keeps_file_equal_to_db(feeds, root, topics):
    _collect()
    feeds.payloads[RSS_URL] = _rss(
        _item(SHARED_LINK, "RAG 입문", "검색 증강 생성 입문"),
        _item(CHUNKING_LINK, "청킹 전략", "바뀐 본문"),
    )
    real_save = services.save_source_version

    def save(draft):
        if draft.external_id == CHUNKING_LINK:
            raise DatabaseError("database is locked")
        return real_save(draft)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(services, "save_source_version", save)
        failed = _collect(topic_ids=[topics.blog.pk])

    assert _report(failed, topics.blog)["failed"] == 1
    assert failed["files"]["unchanged"] == 5  # 파일은 DB 최신(v1) 그대로
    _assert_converged(root)

    retry = _collect(topic_ids=[topics.blog.pk])
    assert _report(retry, topics.blog)["updated"] == 1
    assert retry["files"]["updated"] == 1
    _assert_converged(root)


def test_watermark_save_failure_keeps_committed_counts_and_old_watermark(feeds, root, topics):
    real_update = QuerySet.update

    def update(self, **kwargs):
        if self.model is Topic and "last_collected_at" in kwargs:
            raise DatabaseError("database is locked")
        return real_update(self, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(QuerySet, "update", update)
        failed = _collect()

    assert {(r["status"], r["error_code"]) for r in failed["topics"]} == {
        ("failed", "WATERMARK_SAVE_FAILED")
    }
    # 이미 커밋한 항목은 실패로 지우지 않고 그대로 센다
    assert [r["created"] for r in failed["topics"]] == [2, 2, 1]
    assert failed["versions_created"] == 5
    assert failed["files"]["created"] == 5
    assert set(Topic.objects.values_list("last_collected_at", flat=True)) == {None}

    retry = _collect()
    assert retry["topics_failed"] == []
    assert retry["versions_created"] == 0
    assert None not in set(Topic.objects.values_list("last_collected_at", flat=True))
    _assert_converged(root)


def test_topic_link_failure_keeps_saved_entries_counted_and_relinks_on_retry(feeds, root, topics):
    real_update = QuerySet.update

    def update(self, **kwargs):
        if self.model is SourceDocument and "topic" in kwargs:
            raise DatabaseError("database is locked")
        return real_update(self, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(QuerySet, "update", update)
        failed = _collect()

    assert failed["topics_failed"] == []
    assert [r["created"] for r in failed["topics"]] == [2, 2, 1]
    assert failed["versions_created"] == 5
    assert _db() == (5, 5)  # 새 문서 수 = created 합계
    assert set(_live_docs().values_list("topic_id", flat=True)) == {None}
    _assert_converged(root)

    retry = _collect()
    assert retry["versions_created"] == 0
    assert _document(SHARED_LINK).topic_id == topics.news.pk
    assert None not in set(_live_docs().values_list("topic_id", flat=True))


def test_db_unavailable_during_file_sync_raises_and_next_run_rebuilds_files(feeds, root, topics):
    def plan():
        raise DatabaseError("database disk image is malformed")

    with pytest.MonkeyPatch.context() as mp, pytest.raises(DatabaseError):
        mp.setattr(services, "_markdown_plan", plan)
        services.collect_active_topics()
    assert _db() == (5, 5)
    assert not root.exists()

    retry = _collect()
    assert retry["versions_created"] == 0
    assert retry["files"]["created"] == 5
    _assert_converged(root)


# 9. 파일·DB 작업 사이의 중단 ----------------------------------------------------------------


def test_crash_after_db_commit_before_any_file_is_repaired_by_rerun(feeds, root, topics):
    real_save = services.save_source_version
    saved = []

    def save_then_crash(draft):
        result = real_save(draft)
        saved.append(result)
        if len(saved) == 2:
            raise Crash()
        return result

    with pytest.MonkeyPatch.context() as mp, pytest.raises(Crash):
        mp.setattr(services, "save_source_version", save_then_crash)
        services.collect_active_topics()
    assert _db() == (2, 2)  # arXiv 2건은 커밋됨
    assert Topic.objects.get(pk=topics.arxiv.pk).last_collected_at is None
    assert not root.exists()

    retry = _collect()
    # 새 버전만 보고 파일을 쓰면 arXiv 2건(변경 없음)의 파일이 끝내 생기지 않는다
    assert _counts(_report(retry, topics.arxiv), "created", "unchanged") == {
        "created": 0,
        "unchanged": 2,
    }
    assert retry["files"]["created"] == 5
    _assert_converged(root)


def test_crash_between_temp_write_and_replace_leaves_old_or_no_file_then_converges(
    feeds, root, topics
):
    real_replace = os.replace
    replaced = []

    def replace_then_crash(src, dst):
        if len(replaced) == 2:
            raise Crash()
        replaced.append(dst)
        return real_replace(src, dst)

    with pytest.MonkeyPatch.context() as mp, pytest.raises(Crash):
        mp.setattr(services.os, "replace", replace_then_crash)
        services.collect_active_topics()
    tmp = [p for p in root.iterdir() if p.name.startswith(services.TMP_PREFIX)]
    assert len(tmp) == 1  # fsync까지 끝난 임시 파일만 남고 반쯤 쓴 .md는 없다
    assert len([p for p in root.iterdir() if p.suffix == ".md"]) == 2

    retry = _collect()
    assert _counts(retry["files"], "created", "unchanged", "stale_tmp_removed") == {
        "created": 3,
        "unchanged": 2,
        "stale_tmp_removed": 1,
    }
    _assert_converged(root)


# 11. 파일 이름 안전성 · 충돌 · 경로 포함 ----------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "../../etc/passwd",
        "..\\..\\Windows\\win.ini",
        'a:b*c?d"e<f>g|h',
        "CON",
        "  ...  ",
        "tab\tnew\nline\x00nul\x7f",
        "가" * 200,
        "🙂" * 100,
        ".hidden",
    ],
)
def test_markdown_name_is_safe_and_deterministic(title):
    name = services.markdown_name(title, "https://example.com/a")

    assert name == services.markdown_name(title, "https://example.com/a")
    assert name != services.markdown_name(title, "https://example.com/b")
    assert not set(name) & set('\\/:*?"<>|\x00\x7f\t\n')
    assert not name.startswith((".", " "))
    stem = name.rsplit("-", 1)[0]
    assert len(stem.encode("utf-8")) <= services.MAX_STEM_BYTES
    assert len(name.encode("utf-8")) < 255
    assert name.upper() != "CON.MD"


def test_hostile_title_is_written_inside_the_root(feeds, root, topics):
    feeds.payloads[RSS_URL] = _rss(_item(CHUNKING_LINK, "../../../escape"))

    _collect(topic_ids=[topics.blog.pk])

    [written] = list(root.iterdir())
    assert written.resolve().parent == root.resolve()
    assert not (root.parent / "escape.md").exists()
    _assert_converged(root)


def test_name_collision_never_overwrites_another_articles_file(feeds, root, topics, monkeypatch):
    monkeypatch.setattr(
        services, "markdown_name", lambda title, external_id: "same-000000000000.md"
    )

    summary = _collect(topic_ids=[topics.blog.pk])

    assert _counts(summary["files"], "created", "modified") == {"created": 1, "modified": 1}
    bodies = {v.body_md for v in SourceVersion.objects.all()}
    assert (root / "same-000000000000.md").read_text(encoding="utf-8") in bodies


def test_link_in_place_of_a_file_is_not_followed_outside_the_root(feeds, root, topics, tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("밖의 파일", encoding="utf-8")
    root.mkdir()
    try:
        os.symlink(outside, root / services.markdown_name("청킹 전략", CHUNKING_LINK))
    except (OSError, NotImplementedError):
        pytest.skip("이 환경에서는 심볼릭 링크를 만들 수 없다")

    summary = _collect(topic_ids=[topics.blog.pk])

    assert summary["files"]["failed"] == 1
    assert outside.read_text(encoding="utf-8") == "밖의 파일"


def test_user_edited_file_is_kept_and_reported_as_modified(feeds, root, topics):
    _collect(topic_ids=[topics.blog.pk])
    path = _path(root, _document(CHUNKING_LINK))
    path.write_text("내가 덧붙인 메모\n", encoding="utf-8")

    summary = _collect(topic_ids=[topics.blog.pk])

    assert _counts(summary["files"], "modified", "unchanged") == {"modified": 1, "unchanged": 1}
    assert path.read_text(encoding="utf-8") == "내가 덧붙인 메모\n"


def test_files_of_deleted_sources_are_counted_as_orphans_not_removed(feeds, root, topics):
    _collect(topic_ids=[topics.blog.pk])
    document = _document(CHUNKING_LINK)
    path = _path(root, document)
    SourceDocument.objects.filter(pk=document.pk).update(archived_at=timezone.now())

    summary = _collect(topic_ids=[topics.blog.pk])

    assert _report(summary, topics.blog)["archived"] == 1
    assert summary["files"]["orphaned"] == 1
    assert path.exists()


# 12. 워터마크는 시도가 아니라 결과를 나타낸다 ------------------------------------------------


def test_late_listed_articles_dated_before_the_watermark_are_still_new(feeds, root, topics):
    _collect(topic_ids=[topics.blog.pk])
    since = Topic.objects.get(pk=topics.blog.pk).last_collected_at
    assert since is not None

    def before(delta):
        return format_datetime(since - delta, usegmt=True)

    # arXiv처럼 지난 수집 전에 제출됐지만 이제야 피드에 나온 글은 새 글이다
    feeds.payloads[RSS_URL] = _rss(
        _item(SHARED_LINK, "RAG 입문", "검색 증강 생성 입문"),
        _item(f"{BLOG}/late-1h", "한 시간 늦게 나온 글", pub=before(timedelta(hours=1))),
        _item(f"{BLOG}/late-3d", "주말 지나 나온 글", pub=before(timedelta(days=3, hours=11))),
        _item(f"{BLOG}/stale", "오래된 글", pub=before(timedelta(days=8))),
    )
    report = _report(_collect(topic_ids=[topics.blog.pk]), topics.blog)

    assert _counts(report, "entries", "created", "unchanged", "old", "possible_gap") == {
        "entries": 4, "created": 2, "unchanged": 1, "old": 1, "possible_gap": None,
    }  # fmt: skip
    assert not SourceDocument.objects.filter(external_id=f"{BLOG}/stale").exists()


def test_feed_not_reaching_back_to_the_last_collection_flags_possible_gap(feeds, root, topics):
    since = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    Topic.objects.filter(pk=topics.blog.pk).update(last_collected_at=since)
    feeds.payloads[RSS_URL] = _rss(
        _item(f"{BLOG}/new", "새 글", pub="Tue, 22 Dec 2026 03:00:00 GMT"),
    )

    gap = _report(_collect(topic_ids=[topics.blog.pk]), topics.blog)["possible_gap"]
    assert gap == {"from": since.isoformat(), "to": "2026-12-22T03:00:00+00:00"}

    # 지난 수집 직후라 피드가 그 시각까지 거슬러 가면 7일보다 짧아도 경고하지 않는다
    feeds.payloads[RSS_URL] = _rss(
        _item(f"{BLOG}/new", "새 글", pub="Tue, 22 Dec 2026 03:00:00 GMT"),
        _item(f"{BLOG}/prev", "지난 수집 전 글", pub="Mon, 21 Dec 2026 11:00:00 GMT"),
    )
    Topic.objects.filter(pk=topics.blog.pk).update(last_collected_at=since)
    assert _report(_collect(topic_ids=[topics.blog.pk]), topics.blog)["possible_gap"] is None


def test_cap_limits_new_articles_and_reports_the_skipped_window(feeds, root, topics, monkeypatch):
    monkeypatch.setattr(services, "MAX_NEW_ARTICLES_PER_TOPIC", 2)
    since = datetime(2026, 12, 20, tzinfo=UTC)
    Topic.objects.filter(pk=topics.blog.pk).update(last_collected_at=since)
    feeds.payloads[RSS_URL] = _rss(
        *(
            _item(
                f"https://blog.example.com/posts/{day}",
                f"글 {day}",
                pub=f"{day} Dec 2026 09:00:00 GMT",
            )
            for day in (21, 23, 22)
        )
    )

    report = _report(_collect(topic_ids=[topics.blog.pk]), topics.blog)

    assert _counts(report, "created", "capped") == {"created": 2, "capped": 1}
    assert {d.external_id for d in _live_docs()} == {
        "https://blog.example.com/posts/23",
        "https://blog.example.com/posts/22",
    }
    assert report["possible_gap"] == {"from": since.isoformat(), "to": "2026-12-22T09:00:00+00:00"}


def test_exclude_rules_drop_matching_titles_and_summaries(feeds, root, topics):
    Topic.objects.filter(pk=topics.blog.pk).update(exclude_rules="광고,\n 채용 ")
    feeds.payloads[RSS_URL] = _rss(
        _item("https://blog.example.com/posts/ad", "[광고] 신제품"),
        _item("https://blog.example.com/posts/job", "공지", "엔지니어 채용 안내"),
        _item(CHUNKING_LINK, "청킹 전략", "문단 단위로 자릅니다."),
    )

    report = _report(_collect(topic_ids=[topics.blog.pk]), topics.blog)

    assert _counts(report, "excluded", "created") == {"excluded": 2, "created": 1}


def test_inactive_and_unselected_topics_are_not_fetched(feeds, root, topics):
    Topic.objects.filter(pk=topics.news.pk).update(is_active=False)

    summary = _collect(topic_ids=[topics.news.pk, topics.blog.pk])

    assert [r["topic_id"] for r in summary["topics"]] == [str(topics.blog.pk)]
    assert feeds.calls == [RSS_URL]
    assert set(summary) == {
        "documents_collected",
        "versions_created",
        "source_document_ids",
        "topics",
        "topics_failed",
        "files",
    }


def test_markdown_root_defaults_next_to_the_sqlite_file(settings, tmp_path):
    settings.TOPIC_MARKDOWN_ROOT = ""
    settings.SQLITE_PATH = tmp_path / "data" / "wikify.sqlite3"

    assert services.topic_markdown_root() == (tmp_path / "data" / "topics").resolve()


# API --------------------------------------------------------------------------------------


@pytest.fixture
def api(settings):
    settings.DEV_BYPASS_AUTH = True
    return APIClient()


@pytest.mark.django_db(transaction=True)
def test_collect_api_runs_a_topic_job(api, feeds, root, topics):
    response = api.post("/api/topics/collect/", {}, format="json")

    assert response.status_code == 202
    body = response.json()
    assert set(body) == {"job_id", "job_type", "status"}
    assert body["job_type"] == "topic"
    job = _wait_job(body["job_id"])
    assert job.status == Job.Status.SUCCEEDED
    assert job.result_summary["versions_created"] == 5
    assert job.result_summary["files"]["created"] == 5
    listed = api.get("/api/topics/").json()["results"]
    assert all(t["last_collected_at"] for t in listed)


@pytest.mark.django_db(transaction=True)
def test_collect_api_selected_topics(api, feeds, root, topics):
    response = api.post("/api/topics/collect/", {"topic_ids": [str(topics.blog.pk)]}, format="json")

    job = _wait_job(response.json()["job_id"])
    assert [r["topic_id"] for r in job.result_summary["topics"]] == [str(topics.blog.pk)]


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"topic_ids": []}, "INVALID"),
        ({"topic_ids": ["not-a-uuid"]}, "INVALID"),
        ({"topic_ids": ["00000000-0000-0000-0000-000000000000"]}, "INVALID_SOURCE_INPUT"),
    ],
)
def test_collect_api_rejects_bad_or_empty_selection(api, topics, body, code):
    response = api.post("/api/topics/collect/", body, format="json")

    assert response.status_code == 400
    assert response.json()["error_code"] == code
    assert not Job.objects.exists()


def test_collect_api_without_active_topics_is_400(api, db):
    response = api.post("/api/topics/collect/", {}, format="json")

    assert response.status_code == 400
    assert response.json()["error_code"] == "INVALID_SOURCE_INPUT"


def test_collect_api_requires_authentication(db, settings):
    settings.DEV_BYPASS_AUTH = False

    assert APIClient().post("/api/topics/collect/", {}, format="json").status_code == 401


@pytest.mark.parametrize(
    ("body", "status", "feed_url"),
    [
        ({"keyword": "블로그", "channel": "rss", "feed_url": RSS_URL}, 201, RSS_URL),
        (
            {"keyword": "긴 주소", "channel": "rss", "feed_url": RSS_URL + "?q=" + "a" * 400},
            201,
            RSS_URL + "?q=" + "a" * 400,
        ),
        ({"keyword": "RAG", "channel": "news", "feed_url": ""}, 201, None),
        ({"keyword": "RAG", "channel": "news"}, 201, None),
        ({"keyword": "주소 없음", "channel": "rss"}, 400, None),
        ({"keyword": "스크립트", "channel": "rss", "feed_url": "javascript:alert(1)"}, 400, None),
        ({"keyword": "계정", "channel": "rss", "feed_url": "https://u:p@example.com/f"}, 400, None),
        ({"keyword": "RAG", "channel": "arxiv", "feed_url": RSS_URL}, 400, None),
    ],
)
def test_topic_feed_url_rules(api, db, body, status, feed_url):
    response = api.post("/api/topics/", body, format="json")

    assert response.status_code == status
    if status == 201:
        assert response.json()["feed_url"] == feed_url
        assert response.json()["last_collected_at"] is None
    else:
        assert "feed_url" in response.json()["detail"]
