"""M10-1: 관심 토픽 3채널(arXiv·뉴스·RSS) 피드 수집과 토픽 폴더 `.md` 사본 (docs/SPEC.md §4.6).

DB가 기준(SoT)이고 `.md` 파일은 DB에서 언제든 다시 만들 수 있는 사본이다. 한 번의 수집은
① 토픽마다 피드 항목을 항목 하나당 트랜잭션 하나로 `SourceVersion`에 저장하고
② 숨기지 않은 `topic_auto` 원문 전부의 최신 버전을 토픽 폴더 파일과 맞춘다.
새로 저장한 글만 파일로 쓰면 ①과 ② 사이에 멈춘 글의 파일이 끝내 생기지 않아 매번 전부 맞춘다.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import threading
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from html.entities import html5
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from django.conf import settings
from django.utils import timezone

from collector.exceptions import InvalidSourceInputError, SourceArchivedError
from collector.ingest.extractors import split_paragraphs_to_chunks
from collector.ingest.normalization import (
    MAX_EXTERNAL_ID_LENGTH,
    compute_content_hash,
    compute_job_input_hash,
    normalize_newlines,
)
from collector.ingest.security import safe_fetch_bytes
from collector.ingest.storage import save_source_version
from collector.ingest.types import SourceIngestDraft
from collector.models import SourceDocument, SourceVersion, Topic
from config.exceptions import ApiError
from wiki.jobs import start_job_once
from wiki.models import Job

logger = logging.getLogger(__name__)

MAX_FEED_BYTES = 2 * 1024 * 1024
# arXiv는 처음 받는 검색어의 첫 응답이 10초를 넘는다(실측 13초)
FEED_DEADLINE_SECONDS = 30.0
# 처음 보는 글은 토픽마다 한 번에 최신 20건까지만 받는다. 새 원문마다 Dreaming LLM 호출이 생긴다
MAX_NEW_ARTICLES_PER_TOPIC = 20
# 처음 보는 글은 지난 수집 시각보다 이만큼 앞선 글까지 새 글로 본다. arXiv는 제출(<updated>) 뒤
# 공개까지 주말·휴일이면 사흘 넘게 걸려(실측 83시간) 매일 수집해도 새 논문이 워터마크보다 이르다
NEW_ARTICLE_LOOKBACK = timedelta(days=7)
ARXIV_MAX_RESULTS = 50
ARXIV_API_URL = "https://export.arxiv.org/api/query"
NEWS_RSS_URL = "https://news.google.com/rss/search"
ATOM = "{http://www.w3.org/2005/Atom}"

_ARXIV_ID_RE = re.compile(r"arxiv\.org/abs/(.+?)(?:v\d+)?$")
_UNSAFE_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_EPOCH = datetime.min.replace(tzinfo=UTC)

# runserver 한 프로세스 안에서 수동 수집과 예약 수집이 같은 파일을 번갈아 쓰지 않게 한다
_collect_lock = threading.Lock()


@dataclass(frozen=True)
class FeedEntry:
    external_id: str
    title: str
    link: str
    published_at: datetime | None  # 본문에 싣는 발행일
    time: datetime | None  # 처음 보는 글의 새 글 판정·정렬 기준(갱신 시각, 없으면 발행일)
    summary: str
    authors: tuple[str, ...] = ()


def topic_markdown_root() -> Path:
    """`.md` 사본 폴더. 설정이 비면 SoT 파일 옆 `topics/`(데스크톱은 앱 데이터 `Wikify/topics/`)."""
    configured = getattr(settings, "TOPIC_MARKDOWN_ROOT", None)
    return (
        Path(configured) if configured else Path(settings.SQLITE_PATH).resolve().parent / "topics"
    )


def markdown_name(title: str, external_id: str) -> str:
    """제목(사람이 읽는 부분)과 `external_id` 해시(정체성)로 만든 결정론적 파일 이름.

    경로 구분자·예약 문자·제어 문자·앞뒤 점과 공백을 지우고 50자(UTF-8 200바이트 이하)로 자른다.
    해시 접미사 덕분에 제목이 같은 다른 글이나 Windows 예약 이름(`CON` 등)과 겹치지 않는다.
    """
    stem = " ".join(_UNSAFE_NAME_RE.sub(" ", unicodedata.normalize("NFC", title)).split())
    digest = hashlib.sha256(external_id.encode("utf-8")).hexdigest()[:12]
    return f"{stem[:50].strip(' .') or 'untitled'}-{digest}.md"


def _feed_url(topic: Topic) -> str:
    if topic.channel == Topic.Channel.ARXIV:
        phrase = " ".join(topic.keyword.replace('"', " ").split())
        query = {
            "search_query": f'all:"{phrase}"',
            "sortBy": "lastUpdatedDate",
            "sortOrder": "descending",
            "max_results": ARXIV_MAX_RESULTS,
        }
        return f"{ARXIV_API_URL}?{urlencode(query)}"
    if topic.channel == Topic.Channel.NEWS:
        query = {"q": topic.keyword, "hl": "ko", "gl": "KR", "ceid": "KR:ko"}
        return f"{NEWS_RSS_URL}?{urlencode(query)}"
    if not topic.feed_url:
        raise InvalidSourceInputError("RSS 토픽에 피드 주소가 없습니다.")
    return topic.feed_url


def _text(element: ET.Element | None) -> str:
    return "".join(element.itertext()).strip() if element is not None else ""


def _plain(raw: str, *, html: bool = False) -> str:
    """NFC로 맞추고 문단 안 공백을 한 칸으로 줄인다(같은 글이면 같은 해시).

    HTML로 온 본문(RSS `description`, Atom `type="html"`)만 태그를 벗긴다. 제목과 일반 텍스트의
    `<`는 글자다(arXiv 초록의 `$p<q$`, 제목의 `Vec<T>`).
    """
    if html and "<" in raw:
        raw = BeautifulSoup(raw, "html.parser").get_text(" ")
    text = unicodedata.normalize("NFC", normalize_newlines(raw))
    paragraphs = (" ".join(part.split()) for part in re.split(r"\n\s*\n", text))
    return "\n\n".join(p for p in paragraphs if p)


def _title(element: ET.Element | None) -> str:
    """제목 한 줄. 두 번 이스케이프해 보내는 피드(Django 블로그의 `&#x27;`)가 있어 한 번 더 푼다.

    숫자와 HTML 이름만 푼다. `unescape`는 모르는 이름의 앞부분(`&params;`의 `&para`)도 바꾼다.
    """
    text = re.sub(
        r"&(#?\w+;)",
        lambda m: unescape(m[0]) if m[1][0] == "#" or m[1] in html5 else m[0],
        _text(element),
    )
    return " ".join(_plain(text).split())


def _utc(parse, raw: str) -> datetime | None:
    """날짜가 없거나 읽을 수 없으면 None. 시간대가 없으면 UTC로 본다."""
    try:
        value = parse(raw)
        return (value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone(UTC)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def _link_identity(link: str) -> tuple[str, str] | None:
    """같은 글의 링크를 `external_id`와 정규 링크로 맞춘다. http(s) 링크가 아니면 None.

    스킴·호스트를 소문자로 바꾸고 프래그먼트와 `utm_*` 추적 파라미터를 뺀다(실제 피드가 채널마다
    다른 utm 값을 붙인다). 정규 링크가 255자를 넘으면(Google 뉴스) `external_id`는 그 SHA-256이다.
    """
    try:
        parsed = urlsplit(link)
        hostname = parsed.hostname
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not hostname or "@" in parsed.netloc:
        return None
    query = "&".join(
        part for part in parsed.query.split("&") if part and not part.lower().startswith("utm_")
    )
    canonical = urlunsplit(
        (parsed.scheme.lower(), parsed.netloc.lower(), parsed.path or "/", query, "")
    )
    if len(canonical) <= MAX_EXTERNAL_ID_LENGTH:
        return canonical, canonical
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest(), canonical


def _atom_entry(entry: ET.Element, channel: str) -> FeedEntry | None:
    if channel == Topic.Channel.ARXIV:
        # 2401.01234v2처럼 버전이 붙은 id를 한 문서로 모아 개정판을 새 SourceVersion으로 받는다
        match = _ARXIV_ID_RE.search(_text(entry.find(f"{ATOM}id")))
        identity = match and (f"arxiv:{match[1]}", f"https://arxiv.org/abs/{match[1]}")
    else:
        links = (
            node.get("href", "").strip()
            for node in entry.findall(f"{ATOM}link")
            if node.get("rel", "alternate") == "alternate"
        )
        identity = _link_identity(next(links, ""))
    if identity is None:
        return None
    external_id, link = identity
    summary = entry.find(f"{ATOM}summary")
    if not _text(summary):
        summary = entry.find(f"{ATOM}content")
    updated = _utc(datetime.fromisoformat, _text(entry.find(f"{ATOM}updated")))
    published = _utc(datetime.fromisoformat, _text(entry.find(f"{ATOM}published")))
    authors = (_plain(_text(a.find(f"{ATOM}name"))) for a in entry.findall(f"{ATOM}author"))
    return FeedEntry(
        external_id=external_id,
        title=_title(entry.find(f"{ATOM}title")) or link,
        link=link,
        published_at=published or updated,
        time=updated or published,
        summary=_plain(_text(summary), html=summary is not None and summary.get("type") == "html"),
        authors=tuple(name for name in authors if name),
    )


def _rss_entry(item: ET.Element) -> FeedEntry | None:
    link = _text(item.find("link"))
    guid = item.find("guid")
    if not link and guid is not None and guid.get("isPermaLink", "true") == "true":
        link = _text(guid)
    identity = _link_identity(link)
    if identity is None:
        return None
    external_id, link = identity
    published = _utc(parsedate_to_datetime, _text(item.find("pubDate")))
    return FeedEntry(
        external_id=external_id,
        title=_title(item.find("title")) or link,
        link=link,
        published_at=published,
        time=published,
        summary=_plain(_text(item.find("description")), html=True),
    )


def parse_feed(content: bytes, channel: str) -> list[FeedEntry]:
    """Atom(arXiv 포함)·RSS 2.0 항목을 문서 순서대로 돌려준다. 링크·arXiv id가 없는 항목은 뺀다."""
    try:
        root = ET.fromstring(content)
    except (ET.ParseError, ValueError) as exc:  # ValueError: expat이 모르는 인코딩(EUC-KR 등)
        raise InvalidSourceInputError("피드 XML을 읽을 수 없습니다.") from exc
    if root.tag == f"{ATOM}feed":
        entries = [_atom_entry(entry, channel) for entry in root.findall(f"{ATOM}entry")]
    elif root.tag == "rss":
        entries = [_rss_entry(item) for item in root.findall("channel/item")]
    else:
        raise InvalidSourceInputError("RSS 2.0이나 Atom 피드가 아닙니다.")
    return [entry for entry in entries if entry]


def _draft(entry: FeedEntry, channel: str) -> SourceIngestDraft:
    # 항목 자체의 내용만 담는다. 토픽·채널을 넣으면 같은 글이 토픽마다 다른 해시가 된다
    lines = [f"# {entry.title}", "", f"- 원문: {entry.link}"]
    if entry.published_at:
        lines.append(f"- 발행: {entry.published_at:%Y-%m-%d}")
    if entry.authors:
        lines.append(f"- 저자: {', '.join(entry.authors)}")
    if entry.summary:
        lines += ["", entry.summary]
    body = "\n".join(lines) + "\n"
    # 인용 근거가 되는 청크는 요약만이다. 제목·링크 머리말은 근거가 아니다
    chunks = split_paragraphs_to_chunks(entry.summary or entry.title)
    return SourceIngestDraft(
        source_type=SourceDocument.SourceType.TOPIC_AUTO,
        external_id=entry.external_id,
        title=entry.title,
        original_url=entry.link,
        body_md=body,
        content_hash=compute_content_hash(body),
        chunks=chunks,
        metadata_json={
            "channel": channel,
            # 첫 버전의 제목이 파일 이름을 정한다(제목이 바뀌어도 파일 이름은 그대로)
            "title": entry.title,
            "published_at": entry.published_at.isoformat() if entry.published_at else None,
            "chunk_count": len(chunks),
        },
    )


def _exclude_terms(rules: str | None) -> list[str]:
    terms = re.split(r"[,\n]", unicodedata.normalize("NFC", rules or ""))
    return [term.strip().casefold() for term in terms if term.strip()]


def _collect_topic(topic: Topic, report: dict) -> None:
    """한 토픽의 피드를 읽어 저장하고 결과를 `report`에 센다(도중에 던져도 센 값은 남는다).

    이미 아는 글(같은 `external_id`)은 날짜와 관계없이 해시를 비교해 바뀌었으면 새 버전을 만든다.
    처음 보는 글은 `last_collected_at` 7일 전 이후 글만 최신순으로 상한까지 받는다. 워터마크는
    모든 항목을 저장했을 때만 피드를 읽기 시작한 시각으로 옮긴다.
    """
    started_at = timezone.now()
    resource = safe_fetch_bytes(
        _feed_url(topic), max_bytes=MAX_FEED_BYTES, deadline_seconds=FEED_DEADLINE_SECONDS
    )
    entries: dict[str, FeedEntry] = {}
    for entry in parse_feed(resource.content, topic.channel):
        entries.setdefault(entry.external_id, entry)  # 한 피드 안의 같은 글은 먼저 나온 항목만

    terms = _exclude_terms(topic.exclude_rules)
    wanted = [
        entry
        for entry in entries.values()
        if not any(term in f"{entry.title}\n{entry.summary}".casefold() for term in terms)
    ]
    known = set(
        SourceDocument.objects.filter(
            source_type=SourceDocument.SourceType.TOPIC_AUTO,
            external_id__in=[entry.external_id for entry in wanted],
        ).values_list("external_id", flat=True)
    )
    since = topic.last_collected_at
    new = [
        entry
        for entry in wanted
        if entry.external_id not in known
        and (since is None or entry.time is None or entry.time >= since - NEW_ARTICLE_LOOKBACK)
    ]
    new.sort(key=lambda entry: entry.time or _EPOCH, reverse=True)
    report["capped"] = max(0, len(new) - MAX_NEW_ARTICLES_PER_TOPIC)

    for entry in [e for e in wanted if e.external_id in known] + new[:MAX_NEW_ARTICLES_PER_TOPIC]:
        try:
            result = save_source_version(_draft(entry, topic.channel))
        except SourceArchivedError:
            continue  # 사용자가 지운(숨긴) 원문은 되살리지 않는다
        SourceDocument.objects.filter(pk=result.document.pk, topic__isnull=True).update(topic=topic)
        if not result.created_version:
            report["unchanged"] += 1
        else:
            report["created" if result.version.version_no == 1 else "updated"] += 1

    # 피드가 지난 수집 시각까지 거슬러 가지 않으면 그 사이 글이 빠졌을 수 있다
    times = [entry.time for entry in entries.values() if entry.time]
    if since and times and min(times) > since:
        report["possible_gap"] = {"from": since.isoformat(), "to": min(times).isoformat()}
    Topic.objects.filter(pk=topic.pk).update(last_collected_at=started_at)


def _sync_file(root: Path, document: SourceDocument) -> str:
    versions = list(
        SourceVersion.objects.filter(document=document).defer("body_md").order_by("version_no")
    )
    latest = versions[-1]
    # 첫 버전(불변)의 제목으로 이름을 정해 실행마다 같은 파일을 가리킨다
    target = root / markdown_name(versions[0].metadata_json["title"], document.external_id)
    if target.resolve().parent != root.resolve():
        return "failed"  # 이름 자리에 폴더 밖을 가리키는 링크가 있으면 읽지도 쓰지도 않는다
    exists = target.exists()
    if exists:
        current = compute_content_hash(target.read_bytes().decode("utf-8", "replace"))
        if current == latest.content_hash:
            return "unchanged"
        if all(current != version.content_hash for version in versions):
            return "modified"  # 이 원문의 어떤 버전과도 다르면 사용자가 고친 파일이다
    # 임시 파일에 쓰고 바꿔 반쯤 쓴 .md를 남기지 않는다. 앞선 실행이 남긴 것은 지우고 새로 만든다
    tmp = target.with_name(f".{target.name}.tmp")
    tmp.unlink(missing_ok=True)
    with open(tmp, "xb") as handle:
        handle.write(latest.body_md.encode("utf-8"))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)
    return "updated" if exists else "created"


def sync_topic_markdown() -> dict[str, int]:
    """토픽 폴더를 DB에 맞춘다. 결과의 합계는 숨기지 않은 `topic_auto` 원문 수와 같다."""
    counts = dict.fromkeys(("created", "updated", "unchanged", "modified", "failed"), 0)
    root = topic_markdown_root()
    with contextlib.suppress(OSError):  # 폴더를 못 만들면 아래에서 파일마다 failed로 센다
        root.mkdir(parents=True, exist_ok=True)
    for document in SourceDocument.objects.filter(
        source_type=SourceDocument.SourceType.TOPIC_AUTO, archived_at__isnull=True
    ):
        try:
            counts[_sync_file(root, document)] += 1
        except OSError as exc:
            logger.warning("Topic markdown sync failed with %s", type(exc).__name__)
            counts["failed"] += 1
    return counts


def collect_active_topics(*, topic_ids=None) -> dict:
    """활성 토픽(또는 그중 `topic_ids`)을 수집하고 토픽 폴더를 DB에 맞춘 요약을 돌려준다.

    토픽 하나의 실패는 요약에 남기고 다음 토픽을 계속한다. 워터마크가 그대로라 다음 실행이 같은
    구간을 다시 읽고, 이미 저장한 항목은 `unchanged`가 된다.
    """
    topics = Topic.objects.filter(is_active=True).order_by("created_at", "id")
    if topic_ids is not None:
        topics = topics.filter(pk__in=topic_ids)
    reports = []
    with _collect_lock:
        for topic in topics:
            report = {"topic_id": str(topic.pk), "status": "succeeded", "error_code": None}
            report |= dict.fromkeys(("created", "updated", "unchanged", "capped"), 0)
            report["possible_gap"] = None
            reports.append(report)
            try:
                _collect_topic(topic, report)
            except Exception as exc:
                logger.warning("Topic %s collection failed with %s", topic.pk, type(exc).__name__)
                code = exc.default_code if isinstance(exc, ApiError) else "internal_error"
                report.update(status="failed", error_code=code.upper())
        files = sync_topic_markdown()
    return {
        "versions_created": sum(r["created"] + r["updated"] for r in reports),
        "topics": reports,
        "topics_failed": [r["topic_id"] for r in reports if r["status"] == "failed"],
        "files": files,
    }


def start_topic_collect() -> Job:
    """활성 토픽 수집 Job을 시작한다. 이미 대기·실행 중이면 그 Job을 돌려준다."""
    if not Topic.objects.filter(is_active=True).exists():
        raise InvalidSourceInputError("수집할 활성 관심 토픽이 없습니다.")
    return start_job_once(
        Job.JobType.TOPIC, compute_job_input_hash(Job.JobType.TOPIC), collect_active_topics
    )
