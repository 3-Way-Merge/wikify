"""M10-1: 관심 토픽 3채널(arXiv·뉴스·RSS) 피드 수집과 토픽 폴더 `.md` 사본 (docs/SPEC.md §4.6).

DB가 기준(SoT)이고 `.md` 파일은 DB에서 언제든 다시 만들 수 있는 사본이다. 한 번의 수집은
① 토픽마다 피드 항목을 항목 하나당 트랜잭션 하나로 `SourceVersion`에 저장하고
② 숨기지 않은 `topic_auto` 원문 전부의 최신 버전을 토픽 폴더 파일과 맞춘다.
파일은 DB 커밋 뒤에만 쓰므로 DB에 없는 글이 파일로 남지 않고, ①과 ② 사이나 ② 도중에 멈춰
빠지거나 낡은 파일은 다음 실행의 ②가 고친다. 두 저장소를 한 트랜잭션으로 묶지는 못한다.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import re
import tempfile
import threading
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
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
from collector.ingest.storage import build_collect_result_summary, save_source_version
from collector.ingest.types import SaveSourceResult, SourceIngestDraft
from collector.models import SourceDocument, SourceVersion, Topic
from config.exceptions import ApiError
from wiki.jobs import start_job_once
from wiki.models import Job

logger = logging.getLogger(__name__)

MAX_FEED_BYTES = 2 * 1024 * 1024
FEED_DEADLINE_SECONDS = 10.0
# 처음 보는 글은 토픽마다 한 번에 최신 20건까지만 받는다. 새 원문마다 Dreaming LLM 호출이 생긴다
MAX_NEW_ARTICLES_PER_TOPIC = 20
# 처음 보는 글은 지난 수집 시각보다 이만큼 앞선 글까지 새 글로 본다. arXiv는 제출(<updated>) 뒤
# 공개까지 주말·휴일이면 사흘 넘게 걸려(실측 83시간) 매일 수집해도 새 논문이 워터마크보다 이르다
NEW_ARTICLE_LOOKBACK = timedelta(days=7)
ARXIV_MAX_RESULTS = 50
ARXIV_API_URL = "https://export.arxiv.org/api/query"
NEWS_RSS_URL = "https://news.google.com/rss/search"
ATOM = "{http://www.w3.org/2005/Atom}"
TMP_PREFIX = ".wikify-"
TMP_SUFFIX = ".tmp"
DIGEST_LENGTH = 12
MAX_STEM_CHARS = 60
MAX_STEM_BYTES = 150

ENTRY_OUTCOMES = (
    "invalid",
    "duplicate",
    "excluded",
    "old",
    "capped",
    "archived",
    "failed",
    "created",
    "updated",
    "unchanged",
)
FILE_OUTCOMES = ("created", "updated", "unchanged", "modified", "failed")

_ARXIV_ID_RE = re.compile(r"arxiv\.org/abs/(.+?)(?:v\d+)?$")
_XML_DECL_RE = re.compile(rb"^\s*<\?xml[^>]*?encoding\s*=\s*[\"']([A-Za-z0-9._-]+)[\"']")
_XML_DECL_TEXT_RE = re.compile(r"^\s*<\?xml[^>]*\?>")
_UNSAFE_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_OWN_FILE_RE = re.compile(rf"-[0-9a-f]{{{DIGEST_LENGTH}}}\.md$")
_EPOCH = datetime.min.replace(tzinfo=UTC)

# runserver 한 프로세스 안에서 수동 수집과 예약 수집이 같은 파일을 번갈아 쓰지 않게 한다
_collect_lock = threading.Lock()


@dataclass(frozen=True)
class FeedEntry:
    external_id: str
    title: str
    link: str
    published_at: datetime | None  # 본문에 싣는 발행일
    updated_at: datetime | None  # 처음 보는 글의 새 글 판정·정렬 기준
    summary: str
    authors: tuple[str, ...] = ()

    @property
    def time(self) -> datetime | None:
        return self.updated_at or self.published_at


def topic_markdown_root() -> Path:
    """`.md` 사본 폴더. 설정이 비면 SoT 파일 옆 `topics/`(데스크톱은 앱 데이터 `Wikify/topics/`)."""
    configured = getattr(settings, "TOPIC_MARKDOWN_ROOT", None)
    return (
        Path(configured) if configured else Path(settings.SQLITE_PATH).resolve().parent / "topics"
    )


def markdown_name(title: str, external_id: str) -> str:
    """제목(사람이 읽는 부분)과 `external_id` 해시(정체성)로 만든 결정론적 파일 이름.

    경로 구분자·예약 문자·제어 문자·앞뒤 점과 공백을 지우고, UTF-8 150바이트로 자른다. 해시
    접미사 덕분에 Windows 예약 이름(`CON` 등)과 같아지지 않고 제목이 같은 다른 글과도 갈린다.
    """
    stem = " ".join(_UNSAFE_NAME_RE.sub(" ", unicodedata.normalize("NFC", title)).split())
    stem = stem[:MAX_STEM_CHARS]
    while len(stem.encode("utf-8")) > MAX_STEM_BYTES:
        stem = stem[:-1]
    stem = stem.strip(" .") or "untitled"
    digest = hashlib.sha256(external_id.encode("utf-8")).hexdigest()[:DIGEST_LENGTH]
    return f"{stem}-{digest}.md"


def _feed_url(topic: Topic) -> str:
    if topic.channel == Topic.Channel.ARXIV:
        phrase = " ".join(topic.keyword.replace('"', " ").split())
        query = {
            "search_query": 'all:"' + phrase + '"',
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


def _xml_root(content: bytes) -> ET.Element:
    try:
        return ET.fromstring(content)
    except ValueError:
        # expat은 EUC-KR·CP949 같은 멀티바이트 선언을 읽지 못한다(ValueError). 선언한 코덱으로
        # 풀고 선언을 지운 글자열로 다시 읽는다
        match = _XML_DECL_RE.match(content)
        if match is None:
            raise ET.ParseError("unsupported feed encoding") from None
        try:
            text = content.decode(match.group(1).decode("ascii"))
        except (LookupError, UnicodeDecodeError):
            raise ET.ParseError("undecodable feed") from None
        return ET.fromstring(_XML_DECL_TEXT_RE.sub("", text, count=1))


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


def _utc(value: datetime) -> datetime:
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone(UTC)


def _iso_time(raw: str) -> datetime | None:
    try:
        return _utc(datetime.fromisoformat(raw)) if raw else None
    except ValueError:
        return None


def _rfc822_time(raw: str) -> datetime | None:
    try:
        return _utc(parsedate_to_datetime(raw)) if raw else None
    except (TypeError, ValueError, IndexError):
        return None


def _link_identity(link: str) -> tuple[str, str] | None:
    """같은 글의 링크를 한 정규 링크와 `external_id`로 맞춘다.

    스킴·호스트를 소문자로 바꾸고 프래그먼트와 `utm_*` 추적 파라미터를 뺀다(실제 피드가 채널마다
    다른 utm 값을 붙인다). 정규 링크가 255자를 넘으면 `external_id`는 그 SHA-256이다.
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


def _entry(
    external_id, link, *, title, published, updated, summary, html_summary, authors=()
) -> FeedEntry:
    return FeedEntry(
        external_id=external_id,
        title=" ".join(_plain(title).split()) or link,
        link=link,
        published_at=published or updated,
        updated_at=updated,
        summary=_plain(summary, html=html_summary),
        authors=authors,
    )


def _atom_entry(entry: ET.Element, channel: str) -> FeedEntry | None:
    if channel == Topic.Channel.ARXIV:
        # 2401.01234v2처럼 버전이 붙은 id를 한 문서로 모아 개정판을 새 SourceVersion으로 받는다
        match = _ARXIV_ID_RE.search(_text(entry.find(f"{ATOM}id")))
        if match is None:
            return None
        external_id = f"arxiv:{match.group(1)}"
        link = f"https://arxiv.org/abs/{match.group(1)}"
    else:
        identity = _link_identity(
            next(
                (
                    (node.get("href") or "").strip()
                    for node in entry.findall(f"{ATOM}link")
                    if node.get("rel", "alternate") == "alternate" and node.get("href")
                ),
                "",
            )
        )
        if identity is None:
            return None
        external_id, link = identity
    authors = (_plain(_text(a.find(f"{ATOM}name"))) for a in entry.findall(f"{ATOM}author"))
    summary = entry.find(f"{ATOM}summary")
    if not _text(summary):
        summary = entry.find(f"{ATOM}content")
    return _entry(
        external_id,
        link,
        title=_text(entry.find(f"{ATOM}title")),
        published=_iso_time(_text(entry.find(f"{ATOM}published"))),
        updated=_iso_time(_text(entry.find(f"{ATOM}updated"))),
        summary=_text(summary),
        html_summary=summary is not None and summary.get("type") == "html",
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
    return _entry(
        *identity,
        title=_text(item.find("title")),
        published=_rfc822_time(_text(item.find("pubDate"))),
        updated=None,
        summary=_text(item.find("description")),
        html_summary=True,
    )


def parse_feed(content: bytes, channel: str) -> list[FeedEntry | None]:
    """Atom(arXiv 포함)·RSS 2.0 항목을 문서 순서대로 돌려준다. 링크·arXiv id가 없으면 None."""
    root = _xml_root(content)
    if root.tag == f"{ATOM}feed":
        return [_atom_entry(entry, channel) for entry in root.findall(f"{ATOM}entry")]
    if root.tag == "rss":
        return [_rss_entry(item) for item in root.findall("channel/item")]
    raise ET.ParseError("not an rss or atom feed")


def _body(entry: FeedEntry) -> str:
    """항목 자체의 내용만 담는다. 토픽·채널을 넣으면 같은 글이 토픽마다 다른 해시가 된다."""
    lines = [f"# {entry.title}", "", f"- 원문: {entry.link}"]
    if entry.published_at:
        lines.append(f"- 발행: {entry.published_at:%Y-%m-%d}")
    if entry.authors:
        lines.append(f"- 저자: {', '.join(entry.authors)}")
    if entry.summary:
        lines += ["", entry.summary]
    return "\n".join(lines) + "\n"


def _draft(entry: FeedEntry, channel: str) -> SourceIngestDraft:
    body = _body(entry)
    chunks = split_paragraphs_to_chunks(body)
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


def _error_code(exc: Exception) -> str:
    if isinstance(exc, ET.ParseError):
        return "FEED_PARSE_ERROR"
    if isinstance(exc, ApiError) and type(exc) is not ApiError:
        return exc.default_code.upper()
    return "INTERNAL_ERROR"


def _report(topic: Topic, counts: dict[str, int], entries: int) -> dict:
    return {
        "topic_id": str(topic.pk),
        "channel": topic.channel,
        "status": "succeeded",
        "error_code": None,
        "entries": entries,
        **counts,
        "possible_gap": None,
    }


def _collect_topic(topic: Topic) -> tuple[dict, list[SaveSourceResult]]:
    """한 토픽의 피드를 읽어 저장한다. `entries`는 언제나 `ENTRY_OUTCOMES` 합계와 같다.

    이미 아는 글(같은 `external_id`)은 날짜와 관계없이 해시를 비교해 바뀌었으면 새 버전을 만든다.
    처음 보는 글은 `last_collected_at` 7일 전 이후 글만 최신순으로 상한까지 받는다. 워터마크는
    피드를 읽고 모든 항목을 저장했을 때만 피드를 읽기 시작한 시각으로 옮긴다.
    """
    started_at = timezone.now()
    resource = safe_fetch_bytes(
        _feed_url(topic), max_bytes=MAX_FEED_BYTES, deadline_seconds=FEED_DEADLINE_SECONDS
    )
    parsed = parse_feed(resource.content, topic.channel)
    counts = dict.fromkeys(ENTRY_OUTCOMES, 0)
    counts["invalid"] = parsed.count(None)

    unique: dict[str, FeedEntry] = {}
    for entry in filter(None, parsed):
        if entry.external_id in unique:
            counts["duplicate"] += 1  # 한 피드 안의 같은 글은 먼저 나온 항목만 쓴다
        else:
            unique[entry.external_id] = entry

    terms = _exclude_terms(topic.exclude_rules)
    candidates = []
    for entry in unique.values():
        text = f"{entry.title}\n{entry.summary}".casefold()
        if any(term in text for term in terms):
            counts["excluded"] += 1
        else:
            candidates.append(entry)

    known = dict(
        SourceDocument.objects.filter(
            source_type=SourceDocument.SourceType.TOPIC_AUTO,
            external_id__in=[entry.external_id for entry in candidates],
        ).values_list("external_id", "archived_at")
    )
    since = topic.last_collected_at
    # 겹쳐 읽는 구간의 아는 글은 위에서 해시 비교로 걸러지므로 다시 저장되지 않는다
    threshold = since - NEW_ARTICLE_LOOKBACK if since is not None else None
    todo, fresh = [], []
    for entry in candidates:
        if entry.external_id in known:
            if known[entry.external_id] is not None:
                counts["archived"] += 1  # 사용자가 지운 원문은 되살리지 않는다
            else:
                todo.append(entry)
        elif threshold is not None and entry.time is not None and entry.time < threshold:
            counts["old"] += 1
        else:
            fresh.append(entry)
    fresh.sort(key=lambda entry: entry.time or _EPOCH, reverse=True)
    counts["capped"] = max(0, len(fresh) - MAX_NEW_ARTICLES_PER_TOPIC)
    admitted = fresh[:MAX_NEW_ARTICLES_PER_TOPIC]

    results = []
    for entry in todo + admitted:
        try:
            result = save_source_version(_draft(entry, topic.channel))
        except SourceArchivedError:
            counts["archived"] += 1
            continue
        except Exception as exc:
            logger.warning("Topic %s entry save failed with %s", topic.pk, type(exc).__name__)
            counts["failed"] += 1
            continue
        if not result.created_version:
            counts["unchanged"] += 1
        elif result.version.version_no == 1:
            counts["created"] += 1
        else:
            counts["updated"] += 1
        results.append(result)
        if result.document.topic_id is None:
            try:
                SourceDocument.objects.filter(pk=result.document.pk, topic__isnull=True).update(
                    topic=topic
                )
            except Exception as exc:
                # 저장은 이미 커밋됐다. 다음 실행이 이 글을 다시 저장할 때 토픽을 다시 잇는다
                logger.warning("Topic %s link failed with %s", topic.pk, type(exc).__name__)

    report = _report(topic, counts, len(parsed))
    if counts["failed"]:
        report.update(status="failed", error_code="ENTRY_SAVE_FAILED")
    else:
        try:
            Topic.objects.filter(pk=topic.pk).update(last_collected_at=started_at)
        except Exception as exc:
            # 커밋한 항목은 결과에 남기고 워터마크만 둔다. 다음 실행이 같은 구간을 다시 읽는다
            logger.warning("Topic %s watermark save failed with %s", topic.pk, type(exc).__name__)
            report.update(status="failed", error_code="WATERMARK_SAVE_FAILED")

    # 피드가 지난 수집 시각까지 거슬러 가지 않거나 상한에 걸리면 그 사이 글이 빠졌을 수 있다.
    # 기준은 겹쳐 읽는 구간이 아니라 지난 수집 시각이다(짧은 피드가 매번 경고하지 않게)
    dated = [entry.time for entry in unique.values() if entry.time is not None]
    gap_to = None
    if since is not None and counts["capped"]:
        gap_to = admitted[-1].time or started_at
    elif since is not None and dated and min(dated) > since:
        gap_to = min(dated)
    if gap_to is not None:
        report["possible_gap"] = {"from": since.isoformat(), "to": gap_to.isoformat()}
    return report, results


def _markdown_plan() -> dict:
    """숨기지 않은 `topic_auto` 원문마다 파일 이름·최신 버전·지금까지 쓴 모든 버전 해시."""
    rows = (
        SourceVersion.objects.filter(
            document__source_type=SourceDocument.SourceType.TOPIC_AUTO,
            document__archived_at__isnull=True,
        )
        .order_by("document_id", "version_no")
        .values_list(
            "id",
            "document_id",
            "content_hash",
            "metadata_json",
            "document__external_id",
            "document__title",
        )
    )
    plan: dict = {}
    for version_id, document_id, content_hash, metadata, external_id, title in rows:
        item = plan.get(document_id)
        if item is None:
            # 첫 버전(불변)의 제목으로 이름을 정해 실행마다 같은 파일을 가리킨다
            name = markdown_name((metadata or {}).get("title") or title, external_id)
            item = plan[document_id] = {"name": name, "hashes": set()}
        item["hashes"].add(content_hash)
        item["latest_id"], item["latest_hash"] = version_id, content_hash
    return plan


def _atomic_write(root: Path, target: Path, body: str) -> None:
    """같은 폴더 임시 파일에 쓰고 fsync한 뒤 교체한다. 읽는 쪽은 이전 본문이나 새 본문만 본다."""
    fd, tmp = tempfile.mkstemp(dir=root, prefix=TMP_PREFIX, suffix=TMP_SUFFIX)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(body.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _sync_file(root: Path, item: dict) -> str:
    target = root / item["name"]
    try:
        if target.resolve().parent != root:
            return "failed"  # 이름 자리에 폴더 밖을 가리키는 링크가 있으면 쓰지 않는다
        current = compute_content_hash(target.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        current = None
    except UnicodeDecodeError:
        return "modified"
    except OSError as exc:
        logger.warning("Topic markdown read failed with %s", type(exc).__name__)
        return "failed"
    if current == item["latest_hash"]:
        return "unchanged"
    if current is not None and current not in item["hashes"]:
        # 이 원문의 어떤 버전과도 다르면 사용자가 고쳤거나 다른 파일이다. 덮어쓰지 않는다
        return "modified"
    body = SourceVersion.objects.values_list("body_md", flat=True).get(pk=item["latest_id"])
    try:
        _atomic_write(root, target, body)
    except OSError as exc:
        logger.warning("Topic markdown write failed with %s", type(exc).__name__)
        return "failed"
    return "created" if current is None else "updated"


def sync_topic_markdown() -> dict[str, int]:
    """토픽 폴더를 DB에 맞춘다. 앞선 실행이 멈춰 빠지거나 낡은 파일도 여기서 고쳐진다.

    `created + updated + unchanged + modified + failed`는 숨기지 않은 `topic_auto` 원문 수와 같다.
    `orphaned`는 이 규칙의 이름이지만 맞는 원문이 없는 파일(삭제한 원문 등) 수이고 지우지 않는다.
    """
    plan = _markdown_plan()
    counts = dict.fromkeys((*FILE_OUTCOMES, "orphaned", "stale_tmp_removed"), 0)
    try:
        root = topic_markdown_root()
        root.mkdir(parents=True, exist_ok=True)
        root = root.resolve()
        names = os.listdir(root)
    except OSError as exc:
        logger.warning("Topic markdown folder is unavailable (%s)", type(exc).__name__)
        counts["failed"] = len(plan)
        return counts
    expected = {item["name"] for item in plan.values()}
    for name in names:
        if name.startswith(TMP_PREFIX) and name.endswith(TMP_SUFFIX):
            # 잠금 아래라 남은 임시 파일은 강제 종료된 앞선 쓰기의 것이다
            with contextlib.suppress(OSError):
                os.unlink(root / name)
                counts["stale_tmp_removed"] += 1
        elif _OWN_FILE_RE.search(name) and name not in expected:
            counts["orphaned"] += 1
    for item in plan.values():
        counts[_sync_file(root, item)] += 1
    return counts


def collect_active_topics(*, topic_ids=None) -> dict:
    """활성 토픽(또는 그중 `topic_ids`)을 수집하고 토픽 폴더를 DB에 맞춘 요약을 돌려준다.

    토픽 하나의 실패(조회·파싱·항목 저장)는 요약에 남기고 다음 토픽을 계속한다. DB 자체를 읽지
    못하는 오류만 밖으로 던진다.
    """
    with _collect_lock:
        topics = Topic.objects.filter(is_active=True).order_by("created_at", "id")
        if topic_ids is not None:
            topics = topics.filter(pk__in=topic_ids)
        reports, results = [], []
        for topic in topics:
            try:
                report, saved = _collect_topic(topic)
            except Exception as exc:
                logger.warning("Topic %s collection failed with %s", topic.pk, type(exc).__name__)
                report = _report(topic, dict.fromkeys(ENTRY_OUTCOMES, 0), 0)
                report.update(status="failed", error_code=_error_code(exc))
                saved = []
            reports.append(report)
            results += saved
        files = sync_topic_markdown()

    # 여러 토픽이 같은 글을 찾으면 처음 저장한 결과만 센다
    by_document: dict = {}
    for result in results:
        by_document.setdefault(result.document.pk, result)
    summary = build_collect_result_summary(list(by_document.values()))
    # 채널마다 요약이 달라 한 실행에서 같은 글에 버전이 둘 생길 수 있어 버전은 모두 센다
    summary["versions_created"] = sum(1 for result in results if result.created_version)
    summary.update(
        topics=reports,
        topics_failed=[r["topic_id"] for r in reports if r["status"] == "failed"],
        files=files,
    )
    return summary


def start_topic_collect(*, topic_ids: list[str] | None = None) -> Job:
    """활성 토픽 수집 Job을 시작한다. 같은 토픽 집합의 Job이 대기·실행 중이면 그 Job을 돌려준다."""
    topics = Topic.objects.filter(is_active=True)
    if topic_ids is not None:
        topics = topics.filter(pk__in=topic_ids)
    ids = sorted(str(pk) for pk in topics.values_list("pk", flat=True))
    if not ids:
        raise InvalidSourceInputError("수집할 활성 관심 토픽이 없습니다.")
    return start_job_once(
        Job.JobType.TOPIC,
        compute_job_input_hash(Job.JobType.TOPIC, *ids),
        lambda: collect_active_topics(topic_ids=ids),
    )
