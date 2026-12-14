"""F01 체크포인트: Google 로그인, 허용 목록, Bearer 토큰 인증·만료·회수 테스트 (Google은 가짜)."""

import base64
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.core import signing
from rest_framework.test import APIClient

from collector.auth import authentication, google
from wiki.models import Job

CLIENT_ID = "test-client.apps.googleusercontent.com"
CLIENT_SECRET = "test-client-secret-never-log"
AUTH_CODE = "test-auth-code-never-log"
REDIRECT_URI = "http://localhost:5173/auth/google/callback"
EMAIL = "you@example.com"
INVALID_CODE_MESSAGE = "Google OAuth 인증 코드가 유효하지 않습니다."


def _id_token(**overrides) -> str:
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "exp": int(time.time()) + 3600,
        "email": EMAIL,
        "email_verified": True,
        "name": "테스트 사용자",
    } | overrides
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"eyJhbGciOiJSUzI1NiJ9.{payload}.signature"


@pytest.fixture(autouse=True)
def oauth_settings(settings):
    settings.GOOGLE_OAUTH_CLIENT_ID = CLIENT_ID
    settings.GOOGLE_OAUTH_CLIENT_SECRET = CLIENT_SECRET
    settings.AUTH_ALLOWED_EMAILS = [EMAIL]
    settings.DEV_BYPASS_AUTH = False
    return settings


@pytest.fixture
def google_token_endpoint(monkeypatch):
    """httpx.post를 가짜 Google 토큰 엔드포인트로 바꾸고, 받은 요청을 기록한다."""
    calls = []

    def respond_with(status=200, body=None, raises=None):
        def fake_post(url, data, timeout):
            calls.append({"url": url, "data": data, "timeout": timeout})
            if raises:
                raise raises
            return httpx.Response(status, json=body if body is not None else {})

        monkeypatch.setattr(google.httpx, "post", fake_post)
        return calls

    return respond_with


def _login():
    return APIClient().post(
        "/api/auth/google/", {"code": AUTH_CODE, "redirect_uri": REDIRECT_URI}, format="json"
    )


def _bearer(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


@pytest.mark.django_db
def test_login_issues_token_that_authenticates_api(google_token_endpoint):
    calls = google_token_endpoint(body={"id_token": _id_token(email="You@Example.com")})

    res = _login()

    assert res.status_code == 200
    body = res.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 43200
    assert body["user"] == {"email": EMAIL, "name": "테스트 사용자"}
    assert calls[0]["url"] == "https://oauth2.googleapis.com/token"
    assert calls[0]["data"] == {
        "code": AUTH_CODE,
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "redirect_uri": REDIRECT_URI,
        "grant_type": "authorization_code",
    }
    assert calls[0]["timeout"] == 10
    user = get_user_model().objects.get(username=EMAIL)
    assert (user.email, user.first_name) == (EMAIL, "테스트 사용자")

    assert _bearer(body["access_token"]).get("/api/wiki/pages/").status_code == 200
    assert APIClient().get("/api/wiki/pages/").status_code == 401
    tampered = _bearer(body["access_token"] + "x").get("/api/wiki/pages/")
    assert tampered.status_code == 401
    assert tampered.json()["error_code"] == "UNAUTHORIZED"


@pytest.mark.parametrize("allowed", [["other@example.com"], []])
@pytest.mark.django_db
def test_login_rejects_email_outside_allowlist(google_token_endpoint, settings, allowed):
    settings.AUTH_ALLOWED_EMAILS = allowed
    google_token_endpoint(body={"id_token": _id_token()})

    res = _login()

    assert res.status_code == 403
    assert res.json() == {
        "error_code": "FORBIDDEN",
        "message": "허용되지 않은 계정입니다.",
        "detail": {},
    }
    assert not get_user_model().objects.filter(username=EMAIL).exists()


@pytest.mark.parametrize(
    "claims",
    [
        {"email_verified": False},
        {"aud": "another-client.apps.googleusercontent.com"},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 10},
        {"email": ""},
    ],
)
@pytest.mark.django_db
def test_login_rejects_bad_id_token_claims(google_token_endpoint, claims):
    google_token_endpoint(body={"id_token": _id_token(**claims)})

    res = _login()

    assert res.status_code == 401
    assert res.json()["error_code"] == "UNAUTHORIZED"
    assert res.json()["message"] == INVALID_CODE_MESSAGE


@pytest.mark.django_db
def test_login_rejects_code_google_refuses_without_logging_secrets(google_token_endpoint, caplog):
    google_token_endpoint(status=400, body={"error": "invalid_grant"})

    res = _login()

    assert res.status_code == 401
    assert res.json() == {
        "error_code": "UNAUTHORIZED",
        "message": INVALID_CODE_MESSAGE,
        "detail": {},
    }
    assert AUTH_CODE not in caplog.text
    assert CLIENT_SECRET not in caplog.text


@pytest.mark.parametrize(
    "response",
    [{"status": 500}, {"raises": httpx.ReadTimeout("timed out")}],
)
@pytest.mark.django_db
def test_login_returns_503_when_google_is_down(google_token_endpoint, response):
    google_token_endpoint(**response)

    res = _login()

    assert res.status_code == 503
    assert res.json()["error_code"] == "SERVICE_UNAVAILABLE"


@pytest.mark.django_db
def test_login_returns_503_when_client_is_not_configured(google_token_endpoint, settings):
    settings.GOOGLE_OAUTH_CLIENT_SECRET = ""
    calls = google_token_endpoint(body={"id_token": _id_token()})

    res = _login()

    assert res.status_code == 503
    assert res.json()["error_code"] == "SERVICE_UNAVAILABLE"
    assert calls == []


@pytest.mark.django_db
def test_expired_token_is_rejected(google_token_endpoint, monkeypatch):
    google_token_endpoint(body={"id_token": _id_token()})
    token = _login().json()["access_token"]

    later = time.time() + authentication.ACCESS_TOKEN_TTL_SECONDS + 1
    monkeypatch.setattr(signing, "time", SimpleNamespace(time=lambda: later))

    assert _bearer(token).get("/api/wiki/pages/").status_code == 401


@pytest.mark.django_db
def test_removing_email_from_allowlist_revokes_token(google_token_endpoint, settings):
    google_token_endpoint(body={"id_token": _id_token()})
    token = _login().json()["access_token"]
    assert _bearer(token).get("/api/wiki/pages/").status_code == 200

    settings.AUTH_ALLOWED_EMAILS = []

    res = _bearer(token).get("/api/wiki/pages/")
    assert res.status_code == 401
    assert res.json()["error_code"] == "UNAUTHORIZED"


@pytest.mark.django_db
def test_dev_bypass_still_authenticates_without_token(settings):
    settings.DEV_BYPASS_AUTH = True

    assert APIClient().get("/api/wiki/pages/").status_code == 200


@pytest.mark.django_db
def test_internal_token_endpoint_is_unaffected(settings):
    settings.INTERNAL_API_TOKEN = "internal-test-token"
    job = Job.objects.create(job_type=Job.JobType.COMPILE, input_hash="h")

    client = APIClient()
    client.credentials(HTTP_X_INTERNAL_TOKEN="internal-test-token")

    assert client.get(f"/api/jobs/{job.id}/").status_code == 200
    assert APIClient().get(f"/api/jobs/{job.id}/").status_code == 401
