"""F01: Google OAuth 인가 코드를 교환해 허용된 계정에만 접근 토큰을 발급한다."""

import base64
import json
import logging
import time

import httpx
from django.conf import settings
from django.contrib.auth import get_user_model

from collector.auth.authentication import (
    ACCESS_TOKEN_TTL_SECONDS,
    is_allowed_email,
    issue_access_token,
)
from config.exceptions import ApiError, ServiceUnavailable

logger = logging.getLogger(__name__)

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
GOOGLE_UNAVAILABLE_MESSAGE = "Google 로그인 서비스에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요."


class GoogleAuthError(ApiError):
    # AuthenticationFailed는 인증 클래스가 없는 로그인 뷰에서 DRF가 403으로 바꾸므로 따로 둔다
    status_code = 401
    default_code = "unauthorized"
    default_detail = "Google OAuth 인증 코드가 유효하지 않습니다."


class EmailNotAllowedError(ApiError):
    status_code = 403
    default_code = "forbidden"
    default_detail = "허용되지 않은 계정입니다."


def login_with_google(code: str, redirect_uri: str) -> dict:
    email, name = _exchange_code(code, redirect_uri)
    if not is_allowed_email(email):
        raise EmailNotAllowedError()
    user, _ = get_user_model().objects.get_or_create(
        username=email, defaults={"email": email, "first_name": name[:150]}
    )
    return {
        "access_token": issue_access_token(user),
        "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        "user": {"email": email, "name": name},
    }


def _exchange_code(code: str, redirect_uri: str) -> tuple[str, str]:
    """코드를 Google 토큰 엔드포인트에서 교환하고 ID 토큰의 (이메일, 이름)을 돌려준다."""
    client_id = settings.GOOGLE_OAUTH_CLIENT_ID
    client_secret = settings.GOOGLE_OAUTH_CLIENT_SECRET
    if not client_id or not client_secret:
        logger.warning("GOOGLE_OAUTH_CLIENT_ID or GOOGLE_OAUTH_CLIENT_SECRET is not set.")
        raise ServiceUnavailable(GOOGLE_UNAVAILABLE_MESSAGE)
    try:
        response = httpx.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=10,
        )
    except httpx.HTTPError:
        logger.warning("Google token endpoint request failed.")
        raise ServiceUnavailable(GOOGLE_UNAVAILABLE_MESSAGE) from None
    # 본문은 남기지 않는다. 401은 클라이언트 ID·보안 비밀, 400은 코드·redirect_uri 문제다
    if response.status_code >= 500:
        logger.warning("Google token endpoint returned %s.", response.status_code)
        raise ServiceUnavailable(GOOGLE_UNAVAILABLE_MESSAGE)
    if response.status_code >= 400:
        logger.warning("Google token endpoint rejected the code (%s).", response.status_code)
        raise GoogleAuthError()

    # 서명은 확인하지 않는다: TLS로 Google 토큰 엔드포인트에서 직접 받은 ID 토큰이므로
    # OpenID Connect Core 1.0 §3.1.3.7 6번에 따라 서명 대신 TLS 서버 검증을 쓸 수 있다
    try:
        payload = response.json()["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        valid = (
            claims["iss"] in GOOGLE_ISSUERS
            and claims["aud"] == client_id
            and claims["exp"] > time.time()
            and claims["email_verified"] is True
        )
        email = claims["email"].strip().lower()
        name = str(claims.get("name", ""))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        valid = False
    if not valid or not email:
        raise GoogleAuthError()
    return email, name
