"""202로 응답하는 엔드포인트가 쓰는 비동기 Job 실행 (docs/SPEC.md §5 공용 백엔드 기반)."""

import logging
import os
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from config.exceptions import ApiError
from wiki.locks import advisory_xact_lock
from wiki.models import Job

logger = logging.getLogger(__name__)

# 원문 청크를 읽어 위키 인용을 쓰는 작업. 실행 중에는 원문을 삭제하지 않는다
WIKI_WRITE_JOB_TYPES = (Job.JobType.COMPILE, Job.JobType.DREAMING, Job.JobType.COMPACT)
# PostgreSQL에서도 삭제 판정과 작업 등록·롤백·수락이 서로 앞지르지 않게 한다.
SOURCE_LOCK = "wiki:source-delete"

FAILURE_MESSAGE = "INTERNAL_ERROR: 작업 중 오류가 발생했습니다."
INTERRUPTED_MESSAGE = "INTERRUPTED: 앱이 꺼져 작업이 중단되었습니다."

_executor = ThreadPoolExecutor()

# 이 시간을 넘긴 활성 Job은 프로세스 재시작 등으로 버려진 것으로 보고 실패로 정리한다.
# shortcut: heartbeat 없이 시간으로만 판단한다. 2시간을 넘는 정상 작업이 생기면 늘린다
QUEUED_ORPHAN_AFTER = timedelta(minutes=10)
RUNNING_ORPHAN_AFTER = timedelta(hours=2)


def start_job(job_type: str, input_hash: str, func: Callable[[], dict | None]) -> Job:
    job = Job.objects.create(job_type=job_type, input_hash=input_hash)
    # 커밋 전에 스레드가 돌면 아직 보이지 않는 Job 행을 읽게 된다
    transaction.on_commit(lambda: _executor.submit(_run, job.pk, func))
    return job


def start_job_once(job_type: str, input_hash: str, func: Callable[[], dict | None]) -> Job:
    """같은 입력의 Job이 대기·실행 중이면 그 Job을, 아니면 새 Job을 돌려준다.

    조회와 생성을 한 쓰기 트랜잭션(PG advisory lock, SQLite IMMEDIATE)으로 묶어 동시 요청도
    Job 하나만 만든다. 버려진 활성 Job은 실패로 정리해 같은 입력을 다시 시작할 수 있게 한다.
    """
    with transaction.atomic():
        if job_type in WIKI_WRITE_JOB_TYPES:
            advisory_xact_lock(SOURCE_LOCK)
        advisory_xact_lock(f"job:{job_type}:{input_hash}")
        same = Job.objects.filter(job_type=job_type, input_hash=input_hash)
        now = timezone.now()
        same.filter(
            Q(status=Job.Status.QUEUED, created_at__lt=now - QUEUED_ORPHAN_AFTER)
            | Q(status=Job.Status.RUNNING, started_at__lt=now - RUNNING_ORPHAN_AFTER)
        ).update(status=Job.Status.FAILED, error_message=FAILURE_MESSAGE, finished_at=now)
        active = same.filter(status__in=[Job.Status.QUEUED, Job.Status.RUNNING]).first()
        return active or start_job(job_type, input_hash, func)


def reconcile_interrupted_jobs() -> None:
    """앞선 프로세스가 끝내지 못하고 남긴 Job을 모두 실패로 정리한다.

    이 DB의 Job을 혼자 돌리는 데스크톱 sidecar가 켜질 때만 부른다. 다른 서버 프로세스가 있으면
    그쪽에서 실행 중인 Job까지 실패로 바꾸고 원문 삭제 보호(409)도 풀린다.
    """
    count = Job.objects.filter(status__in=[Job.Status.QUEUED, Job.Status.RUNNING]).update(
        status=Job.Status.FAILED, error_message=INTERRUPTED_MESSAGE, finished_at=timezone.now()
    )
    if count:
        logger.warning("Marked %d jobs interrupted by the last shutdown as failed", count)


def has_active_job(job_types) -> bool:
    """대기·실행 중인 Job이 있는지. 버려진 Job(위 기준 시간 초과)은 세지 않는다."""
    now = timezone.now()
    return (
        Job.objects.filter(job_type__in=job_types)
        .filter(
            Q(status=Job.Status.QUEUED, created_at__gte=now - QUEUED_ORPHAN_AFTER)
            | Q(status=Job.Status.RUNNING, started_at__gte=now - RUNNING_ORPHAN_AFTER)
        )
        .exists()
    )


def _failure_message(exc: Exception) -> str:
    # 도메인 에러는 클래스에 고정된 코드·문구만 쓴다. 예외 인스턴스의 문구는 쓰지 않는다
    if isinstance(exc, ApiError) and type(exc) is not ApiError:
        return f"{exc.default_code.upper()}: {exc.default_detail}"
    return FAILURE_MESSAGE


def _source(filename: str) -> str:
    # 절대 경로는 호스트 구조를 드러낸다. 프로젝트 파일은 backend/ 기준 상대 경로, 밖은 파일 이름만
    relative = os.path.relpath(filename, settings.BASE_DIR)
    return os.path.basename(filename) if relative.startswith("..") else relative


def _run(job_id, func: Callable[[], dict | None]) -> None:
    jobs = Job.objects.filter(pk=job_id)
    try:
        jobs.update(status=Job.Status.RUNNING, started_at=timezone.now())
        try:
            result = func()
            # 결과를 저장하지 못해도(예: JSON에 실을 수 없는 값) running으로 남기지 않는다
            jobs.update(
                status=Job.Status.SUCCEEDED,
                result_summary=result,
                finished_at=timezone.now(),
            )
        except Exception as exc:
            # 예외 문구에는 자격 정보가 섞일 수 있다
            # DB에는 고정 문구만, 로그에는 종류와 위치만 남긴다
            logger.error(
                "Job %s failed with %s [%s]",
                job_id,
                type(exc).__name__,
                " <- ".join(
                    f"{_source(f.filename)}:{f.lineno}"
                    for f in traceback.extract_tb(exc.__traceback__)
                ),
            )
            jobs.update(
                status=Job.Status.FAILED,
                error_message=_failure_message(exc),
                finished_at=timezone.now(),
            )
    finally:
        connection.close()
