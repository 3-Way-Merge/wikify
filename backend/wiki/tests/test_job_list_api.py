"""GET /api/jobs/: 문제 해결 로그의 최근 작업 (docs/SPEC.md §2)."""

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from wiki.models import Job


@pytest.mark.django_db
def test_lists_latest_twenty_jobs_newest_first(settings):
    settings.DEV_BYPASS_AUTH = True
    now = timezone.now()
    jobs = [Job.objects.create(job_type="collect", input_hash=f"{n:064d}") for n in range(25)]
    for n, job in enumerate(jobs):
        Job.objects.filter(pk=job.pk).update(created_at=now - timedelta(minutes=n))

    response = APIClient().get("/api/jobs/")

    assert response.status_code == 200
    assert [job["job_id"] for job in response.json()] == [str(job.pk) for job in jobs[:20]]


@pytest.mark.django_db
def test_requires_authentication(settings):
    settings.DEV_BYPASS_AUTH = False
    assert APIClient().get("/api/jobs/").status_code == 401
