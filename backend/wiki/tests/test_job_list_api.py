"""GET /api/jobs/: 문제 해결 로그의 최근 작업 요약 (docs/SPEC.md §2)."""

import time
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from wiki.jobs import start_job
from wiki.models import Job

KEYS = {"job_id", "job_type", "status", "error_message", "created_at", "started_at", "finished_at"}


@pytest.mark.django_db
def test_lists_latest_twenty_jobs_newest_first_without_summary(settings):
    settings.DEV_BYPASS_AUTH = True
    now = timezone.now()
    for n in range(25):
        job = Job.objects.create(
            job_type="collect", input_hash=f"{n:064d}", result_summary={"title": "원문 제목"}
        )
        Job.objects.filter(pk=job.pk).update(created_at=now - timedelta(minutes=n))

    response = APIClient().get("/api/jobs/")

    assert response.status_code == 200
    body = response.json()
    assert [job["job_id"] for job in body] == [
        str(pk) for pk in Job.objects.order_by("-created_at").values_list("pk", flat=True)[:20]
    ]
    assert all(set(job) == KEYS for job in body)
    assert "원문 제목" not in response.content.decode()


@pytest.mark.django_db
def test_requires_authentication(settings):
    settings.DEV_BYPASS_AUTH = False
    assert APIClient().get("/api/jobs/").status_code == 401


@pytest.mark.django_db(transaction=True)
def test_failed_job_shows_only_fixed_message(settings, caplog):
    # 예외 문구에 원문 내용·키가 섞여도 목록과 로그에는 고정 문구·예외 종류·위치만 남는다.
    settings.DEV_BYPASS_AUTH = True

    def leak():
        raise ValueError("원문 본문 LEAK sk-proj-LEAK000000000000 Bearer LEAKtoken")

    job = start_job("compile", "b" * 64, leak)
    deadline = time.monotonic() + 5
    while Job.objects.get(pk=job.pk).status != Job.Status.FAILED:
        assert time.monotonic() < deadline
        time.sleep(0.05)

    response = APIClient().get("/api/jobs/")

    assert response.json()[0]["error_message"] == "INTERNAL_ERROR: 작업 중 오류가 발생했습니다."
    assert "LEAK" not in response.content.decode()
    assert "ValueError" in caplog.text
    assert "LEAK" not in caplog.text
