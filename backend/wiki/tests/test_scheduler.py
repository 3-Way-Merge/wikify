"""일일 자동 실행과 놓친 실행 보충 (docs/adr/0009의 8개 시나리오)."""

import threading
import time as clock
from datetime import UTC, datetime, time, timedelta

import httpx
import pytest
from django.utils import timezone

from collector.exceptions import SourceFetchError
from collector.models import Topic
from collector.topic import services as topics
from wiki import scheduler, services
from wiki.jobs import INTERRUPTED_MESSAGE, reconcile_interrupted_jobs, start_job_once
from wiki.models import Job, WikiSchema
from wiki.scheduler import DREAMING, KST, RETRY_AFTER, TOPIC, due_steps, latest_slot, tick

SLOT = datetime(2026, 12, 22, 2, 0, tzinfo=KST)
H = timedelta(hours=1)
INSTALLED_AT = scheduler._installed_at  # daily 픽스처가 바꿔 끼우기 전의 것


@pytest.mark.parametrize(
    ("now", "slot"),
    [
        (SLOT, SLOT),
        (SLOT - timedelta(seconds=1), SLOT - 24 * H),
        (SLOT + 21 * H, SLOT),
        (datetime(2026, 12, 31, 17, 1, tzinfo=UTC), datetime(2027, 1, 1, 2, 0, tzinfo=KST)),
    ],
)
def test_latest_slot(now, slot):
    assert latest_slot(now, time(2, 0)) == slot


@pytest.mark.parametrize(
    ("installed_at", "has_topics", "collected_at", "dreamed_at", "steps"),
    [
        (SLOT - 90 * H, True, None, SLOT - 72 * H, [TOPIC, DREAMING]),  # ① 며칠 꺼져 있었음
        (SLOT - 90 * H, True, SLOT + H, SLOT - 24 * H, [DREAMING]),  # ④ 수집만 끝남
        (SLOT - 90 * H, True, SLOT + 2 * H, SLOT + H, [DREAMING]),  # 수집 도중 시작한 Dreaming
        (SLOT - 90 * H, True, SLOT + H, SLOT + 2 * H, []),  # 둘 다 끝남
        (SLOT - 90 * H, False, None, SLOT - H, [DREAMING]),  # ⑦ 토픽도 새 원문도 없는 날
        (SLOT - 90 * H, False, None, SLOT + H, []),
        (SLOT - 90 * H, False, SLOT + 3 * H, SLOT + H, []),  # 낮에 첫 토픽을 등록해 직접 수집
        (SLOT + H, True, None, None, []),  # ⑧ 실행 시각 뒤에 설치
        (SLOT - H, False, None, None, [DREAMING]),  # 설치 다음 날
    ],
)
def test_due_steps(installed_at, has_topics, collected_at, dreamed_at, steps):
    assert due_steps(SLOT, installed_at, has_topics, collected_at, dreamed_at) == steps


@pytest.fixture
def daily(transactional_db, settings, monkeypatch, tmp_path):
    """실행 시각이 30분 전이고 오래전에 설치한 앱. 피드는 부르지 않는다."""
    # 커밋되는 테스트 DB는 앞 테스트가 비웠으므로 Dreaming이 쓰는 프리셋을 직접 만든다
    WikiSchema.objects.get_or_create(name="개념 위키", mode="preset", revision=1, rules_json={})
    settings.WIKIFY_DREAMING_TIME_KST = (timezone.now() - H / 2).astimezone(KST).time()
    settings.TOPIC_MARKDOWN_ROOT = str(tmp_path)
    monkeypatch.setattr(scheduler, "_installed_at", lambda: datetime(2020, 1, 1, tzinfo=UTC))
    monkeypatch.setattr(topics, "_collect_topic", lambda topic, report: None)


def _topic(keyword):
    topic = Topic.objects.create(keyword=keyword, channel="arxiv")
    Topic.objects.filter(pk=topic.pk).update(created_at=timezone.now() - 48 * H)


def _ticks(count, retry_at, now=None):
    for _ in range(count):
        tick(now or timezone.now(), retry_at)
        deadline = clock.monotonic() + 5
        while Job.objects.filter(status__in=["queued", "running"]).exists():
            assert clock.monotonic() < deadline
            clock.sleep(0.02)


def _jobs():
    return list(Job.objects.order_by("created_at").values_list("job_type", "status"))


def test_missed_days_run_once_and_a_failed_topic_does_not_stop_dreaming(daily, monkeypatch):
    def collect(topic, report):
        if topic.keyword == "고장":
            raise SourceFetchError()

    monkeypatch.setattr(topics, "_collect_topic", collect)
    _topic("정상")
    _topic("고장")
    before = timezone.now() - 72 * H
    for job_type in ("topic", "dreaming"):
        Job.objects.create(job_type=job_type, input_hash="x", status="succeeded")
    Job.objects.update(created_at=before, finished_at=before)

    _ticks(6, {})

    done = [("topic", "succeeded"), ("dreaming", "succeeded")]
    assert _jobs()[2:] == done
    collected = Job.objects.filter(job_type="topic").latest("created_at")
    assert len(collected.result_summary["topics_failed"]) == 1

    topics.start_topic_collect()  # 낮에 누른 [지금 수집]은 Dreaming을 또 부르지 않는다
    _ticks(3, {})
    assert _jobs()[2:] == [*done, ("topic", "succeeded")]


def test_failed_dreaming_is_retried_alone_after_the_interval(daily, monkeypatch):
    _topic("정상")
    retry_at = {}
    with monkeypatch.context() as broken:
        broken.setattr(services, "run_dreaming", lambda: 1 / 0)
        _ticks(5, retry_at)
    assert _jobs() == [("topic", "succeeded"), ("dreaming", "failed")]

    _ticks(1, retry_at, timezone.now() + RETRY_AFTER - timedelta(minutes=1))
    assert len(_jobs()) == 2
    _ticks(3, retry_at, timezone.now() + RETRY_AFTER)
    assert _jobs()[2:] == [("dreaming", "succeeded")]


def test_late_catchup_does_not_push_back_the_next_daily_run(daily, settings):
    settings.WIKIFY_DREAMING_TIME_KST = (timezone.now() + H).astimezone(KST).time()
    retry_at = {}
    _ticks(2, retry_at)
    assert _jobs() == [("dreaming", "succeeded")]
    _ticks(1, retry_at, timezone.now() + H + timedelta(minutes=1))
    assert len(_jobs()) == 2


def test_fresh_install_waits_for_its_first_slot(daily, settings, monkeypatch):
    monkeypatch.setattr(scheduler, "_installed_at", INSTALLED_AT)
    installed, minute = INSTALLED_AT(), timedelta(minutes=1)
    settings.WIKIFY_DREAMING_TIME_KST = (installed - minute).astimezone(KST).time()
    _ticks(2, {}, installed + minute)
    assert _jobs() == []

    settings.WIKIFY_DREAMING_TIME_KST = (installed + minute).astimezone(KST).time()
    _ticks(1, {}, installed + 2 * minute)
    assert _jobs() == [("dreaming", "succeeded")]


def test_no_key_or_offline_starts_nothing_until_it_recovers(daily, settings, monkeypatch):
    _topic("정상")
    calls = []

    def offline(url, **kwargs):
        calls.append(url)
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(scheduler.httpx, "get", offline)
    monkeypatch.setattr(services, "run_dreaming", lambda: {"sources_read": 0})
    settings.USE_MOCK_LLM = False
    settings.LLM_API_KEY = ""
    retry_at = {}
    _ticks(2, retry_at)
    assert calls == [] and _jobs() == []

    settings.LLM_API_KEY = "sk-ant-test-key-0000000000"
    _ticks(2, retry_at)
    assert len(calls) == 2 and _jobs() == []

    monkeypatch.setattr(scheduler.httpx, "get", lambda url, **kwargs: httpx.Response(404))
    _ticks(3, retry_at)
    assert _jobs() == [("topic", "succeeded"), ("dreaming", "succeeded")]


def test_interrupted_dreaming_blocks_until_reconciled_then_runs_again(daily):
    done = Job.objects.create(job_type="collect", input_hash="a", status="succeeded")
    queued = Job.objects.create(job_type="compile", input_hash="b")
    running = Job.objects.create(
        job_type="dreaming",
        input_hash=services.DREAMING_HASH,
        status="running",
        started_at=timezone.now() - 10 * H,
    )
    Job.objects.update(created_at=timezone.now() - 10 * H)
    tick(timezone.now(), {})  # 도는 중에 노트북이 오래 잠들었어도 하나 더 시작하지 않는다
    assert Job.objects.count() == 3

    reconcile_interrupted_jobs()

    for job in (queued, running):
        job.refresh_from_db()
        assert (job.status, job.error_message) == (
            "failed",
            INTERRUPTED_MESSAGE,
        ) and job.finished_at
    done.refresh_from_db()
    assert done.status == "succeeded" and done.finished_at is None
    _ticks(3, {})
    assert _jobs()[3:] == [("dreaming", "succeeded")]


@pytest.mark.parametrize(
    ("running", "after"),
    [("dreaming", []), ("compile", [("dreaming", "succeeded")])],
)
def test_scheduled_run_waits_for_any_job_and_accepts_a_manual_dreaming(daily, running, after):
    release = threading.Event()

    def slow():
        release.wait(5)
        return {}

    start_job_once(running, services.DREAMING_HASH, slow)
    tick(timezone.now(), {})
    assert Job.objects.count() == 1
    release.set()
    _ticks(3, {})
    assert _jobs() == [(running, "succeeded"), *after]
