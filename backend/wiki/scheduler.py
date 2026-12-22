"""데스크톱 sidecar의 일일 자동 실행: 토픽 수집 → Dreaming (docs/adr/0009).

완료 여부는 Job 행에서만 읽는다. 앱이 꺼져 있던 동안 놓친 실행도 "가장 최근에 지난 실행 시각
이후 성공한 Job이 있는가" 하나로 판단하므로, 며칠을 놓쳐도 한 번만 돈다.
"""

import logging
import time
from datetime import datetime, timedelta, timezone

import httpx
from django.conf import settings
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.db.models import Max, Min
from django.utils.timezone import now as utc_now

from collector.models import Topic
from collector.topic.services import start_topic_collect
from wiki.credentials import chat_config
from wiki.errors import LlmKeyInvalid
from wiki.jobs import reconcile_interrupted_jobs
from wiki.models import Job
from wiki.services import start_dreaming

logger = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))  # 한국은 서머타임이 없다
TICK_SECONDS = 60
# 늘 실패하는 원문 하나 때문에 LLM을 계속 부르지 않게 한다. 앱을 다시 켜면 바로 시도한다
RETRY_AFTER = timedelta(hours=6)
TOPIC, DREAMING = Job.JobType.TOPIC, Job.JobType.DREAMING


def latest_slot(now, at) -> datetime:
    """`now` 이전의 가장 최근 실행 시각(매일 `at` KST)."""
    slot = datetime.combine(now.astimezone(KST), at, KST)
    return slot if slot <= now else slot - timedelta(days=1)


def due_steps(slot, installed_at, has_topics, collected_at, dreamed_at) -> list[str]:
    """`slot` 몫으로 아직 하지 않은 단계. 새 원문이 없어도 Dreaming은 하루 한 번 돈다."""
    if slot < installed_at:
        return []
    steps = [TOPIC] if has_topics and collected_at is None else []
    # has_topics가 아니면 그날 몫의 수집이 없었다. 낮에 직접 누른 수집을 기준으로 삼지 않는다
    if dreamed_at is None or dreamed_at < ((has_topics and collected_at) or slot):
        steps.append(DREAMING)
    return steps


def _installed_at():
    """DB를 처음 만든 시각. 설치 전 일정은 보충하지 않는다."""
    return MigrationRecorder.Migration.objects.aggregate(at=Min("applied"))["at"]


def _llm_reachable() -> bool:
    """오프라인에서 돈 Dreaming은 URL·Notion을 못 읽고도 0건으로 성공하므로 시작 전에 본다."""
    if settings.USE_MOCK_LLM:
        return True
    try:
        httpx.get(chat_config().base_url, timeout=5)  # 키를 보내지 않는다. 응답 코드는 상관없다
    except (LlmKeyInvalid, httpx.HTTPError):
        return False
    return True


def tick(now, retry_at: dict) -> None:
    """할 일이 있으면 Job 하나만 시작한다. 다음 단계는 다음 tick이 Job 행을 다시 읽어 정한다."""
    # 켜질 때 정리했으므로 남은 활성 Job은 모두 살아 있다. has_active_job처럼 2시간이 지난 것을 빼면
    # 도는 중에 잠든 노트북이 깨어날 때 같은 Dreaming을 하나 더 시작한다
    if Job.objects.filter(status__in=[Job.Status.QUEUED, Job.Status.RUNNING]).exists():
        return
    slot = latest_slot(now, settings.WIKIFY_DREAMING_TIME_KST)
    done = Job.objects.filter(status=Job.Status.SUCCEEDED)
    steps = due_steps(
        slot,
        _installed_at(),
        # 실행 시각 뒤에 등록한 토픽은 다음 날부터
        Topic.objects.filter(is_active=True, created_at__lt=slot).exists(),
        # 첫 성공만 본다. 낮에 누른 [지금 수집]이 Dreaming을 또 부르지 않는다
        done.filter(job_type=TOPIC, created_at__gte=slot).aggregate(at=Min("finished_at"))["at"],
        # 시작 시각이다. 수집 도중 시작한 Dreaming은 새 글을 보지 못했다
        done.filter(job_type=DREAMING).aggregate(at=Max("created_at"))["at"],
    )
    step = next((s for s in steps if now >= retry_at.get((slot, s), now)), None)
    if step is None or not _llm_reachable():
        return
    retry_at[slot, step] = now + RETRY_AFTER
    (start_topic_collect if step == TOPIC else start_dreaming)()


def run() -> None:
    """sidecar의 데몬 스레드. 남은 Job 정리는 자동 실행이 꺼져 있어도 한다."""
    reconcile_interrupted_jobs()
    retry_at = {}
    while settings.WIKIFY_AUTO_DREAMING:
        try:
            tick(utc_now(), retry_at)
        except Exception as exc:
            logger.warning("Scheduler tick failed with %s", type(exc).__name__)
        finally:
            connection.close()
        time.sleep(TICK_SECONDS)
