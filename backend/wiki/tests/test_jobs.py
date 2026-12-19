import threading
import time
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from wiki import jobs
from wiki.errors import CitationVerificationFailed
from wiki.jobs import start_job, start_job_once
from wiki.models import Job

JOB_KEYS = {
    "job_id",
    "job_type",
    "status",
    "result_summary",
    "error_message",
    "started_at",
    "finished_at",
}


def _wait_until_finished(job_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = Job.objects.get(pk=job_id)
        if job.status in (Job.Status.SUCCEEDED, Job.Status.FAILED):
            return job
        time.sleep(0.05)
    pytest.fail(f"Job {job_id}이 5초 안에 끝나지 않았다")


@pytest.mark.django_db(transaction=True)
def test_succeeded_job_is_returned_by_jobs_endpoint(settings):
    settings.DEV_BYPASS_AUTH = True
    summary = {"documents_collected": 1, "versions_created": 1, "source_document_ids": []}

    job = start_job("collect", "a" * 64, lambda: summary)
    finished = _wait_until_finished(job.pk)
    response = APIClient().get(f"/api/jobs/{job.pk}/")

    assert finished.status == Job.Status.SUCCEEDED
    assert response.status_code == 200
    assert set(response.json()) == JOB_KEYS
    assert response.json()["result_summary"] == summary


@pytest.mark.django_db(transaction=True)
def test_job_is_running_with_started_at_while_func_runs():
    seen = []

    def work():
        seen.append(Job.objects.get(input_hash="f" * 64))

    job = start_job("collect", "f" * 64, work)
    finished = _wait_until_finished(job.pk)

    assert job.status == Job.Status.QUEUED and job.started_at is None
    assert seen[0].status == Job.Status.RUNNING and seen[0].started_at is not None
    assert finished.status == Job.Status.SUCCEEDED and finished.started_at == seen[0].started_at


@pytest.mark.django_db(transaction=True)
def test_failed_job_records_generic_error_without_exception_text(caplog):
    def boom():
        raise RuntimeError("secret-xyz")

    job = start_job("collect", "b" * 64, boom)
    finished = _wait_until_finished(job.pk)

    assert finished.status == Job.Status.FAILED
    assert finished.error_message == "INTERNAL_ERROR: 작업 중 오류가 발생했습니다."
    assert "secret-xyz" not in finished.error_message
    assert "RuntimeError" in caplog.text
    assert "secret-xyz" not in caplog.text


@pytest.mark.django_db(transaction=True)
def test_failed_job_log_has_no_absolute_source_path(caplog, settings):
    def boom():
        raise RuntimeError("x")

    finished = _wait_until_finished(start_job("collect", "8" * 64, boom).pk)

    assert finished.status == Job.Status.FAILED
    assert "wiki/tests/test_jobs.py:" in caplog.text
    assert str(settings.BASE_DIR) not in caplog.text


@pytest.mark.django_db(transaction=True)
def test_failed_job_records_domain_error_code_and_fixed_text():
    def fail():
        raise CitationVerificationFailed({"secret": "secret-xyz"})

    job = start_job("compile", "c" * 64, fail)
    finished = _wait_until_finished(job.pk)

    assert finished.status == Job.Status.FAILED
    assert finished.error_message == (
        "CITATION_VERIFICATION_FAILED: 인용문이 원문 구간과 일치하지 않아 위키 반영을 중단했습니다."
    )


@pytest.mark.django_db(transaction=True)
def test_job_whose_result_cannot_be_saved_fails_with_fixed_text():
    """완료 기준 21: 성공 결과 저장이 예외면 running으로 남지 않고 고정 문구로 실패한다."""
    # JSON으로 못 바꾸는 값은 두 DB 모두 저장 전에 실패한다(SQLite는 짝 없는 서로게이트도 저장함)
    job = start_job("collect", "9" * 64, lambda: {"x": {"secret-value"}})
    finished = _wait_until_finished(job.pk)

    assert finished.status == Job.Status.FAILED
    assert finished.error_message == "INTERNAL_ERROR: 작업 중 오류가 발생했습니다."
    assert "secret-value" not in finished.error_message
    assert finished.finished_at is not None


@pytest.mark.django_db
def test_orphaned_queued_job_is_failed_and_a_new_one_starts():
    stale = Job.objects.create(job_type="compile", input_hash="d" * 64)
    Job.objects.filter(pk=stale.pk).update(created_at=timezone.now() - timedelta(minutes=30))

    job = start_job_once("compile", "d" * 64, lambda: None)

    assert job.pk != stale.pk
    assert Job.objects.get(pk=stale.pk).status == Job.Status.FAILED


@pytest.mark.django_db(transaction=True)
def test_concurrent_requests_for_same_input_start_one_job(monkeypatch):
    real_filter = Job.objects.filter
    barrier = threading.Barrier(2)
    # 첫 Job이 끝나면 두 번째 요청이 새 Job을 만드는 게 맞으므로 경합 동안 실행 중으로 붙잡는다
    release = threading.Event()

    def slow_start(job_type, input_hash, func):
        # 락이 없으면 두 요청이 모두 활성 Job을 못 찾은 채 여기까지 온다
        time.sleep(0.3)
        return real_start(job_type, input_hash, func)

    real_start = jobs.start_job
    monkeypatch.setattr(jobs, "start_job", slow_start)
    results = []

    def request():
        barrier.wait()
        try:
            results.append(start_job_once("compile", "e" * 64, release.wait).pk)
        finally:
            connection.close()

    threads = [threading.Thread(target=request) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    release.set()

    # 두 요청 모두 같은 Job을 받는다(잠금 없이 SQLite가 한쪽을 'database is locked'로 끝내면 1건)
    assert len(results) == 2
    assert len(set(results)) == 1
    assert real_filter(input_hash="e" * 64).count() == 1


@pytest.mark.django_db(transaction=True)
def test_reindex_endpoint_reuses_active_job(settings, monkeypatch):
    from wiki import versions

    settings.DEV_BYPASS_AUTH = True
    event = threading.Event()

    def reindex():
        event.wait(5)
        return {"reindexed": 3, "failed": []}

    monkeypatch.setattr(versions, "reindex_all", reindex)
    client = APIClient()
    try:
        first = client.post("/api/wiki/reindex/")
        assert first.status_code == 202
        assert client.get("/api/jobs/active/").json()["active"]
        second = client.post("/api/wiki/reindex/")
        assert first.json()["job_id"] == second.json()["job_id"]
    finally:
        event.set()
    done = _wait_until_finished(first.json()["job_id"])
    assert done.result_summary == {"reindexed": 3, "failed": []}
    assert not client.get("/api/jobs/active/").json()["active"]
