"""F01: 로그인 후 API 인증. `django.core.signing`으로 서명한 Bearer 접근 토큰을 확인한다."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

ACCESS_TOKEN_SALT = "collector.auth.access_token"
ACCESS_TOKEN_TTL_SECONDS = 43200  # 12시간


def is_allowed_email(email: str) -> bool:
    return email.lower() in settings.AUTH_ALLOWED_EMAILS


def issue_access_token(user) -> str:
    return signing.dumps({"uid": user.pk}, salt=ACCESS_TOKEN_SALT)


class BearerTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <token>`의 서명·만료를 확인하고, 요청마다 허용 목록을 다시 본다."""

    def authenticate(self, request):
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer":
            return None
        User = get_user_model()
        try:
            payload = signing.loads(
                token.strip(), salt=ACCESS_TOKEN_SALT, max_age=ACCESS_TOKEN_TTL_SECONDS
            )
            user = User.objects.get(pk=payload["uid"], is_active=True)
        except (signing.BadSignature, User.DoesNotExist):
            raise AuthenticationFailed("로그인이 만료되었거나 유효하지 않습니다.") from None
        # 허용 목록에서 이메일을 지우면 이미 발급한 토큰도 바로 막힌다
        if not is_allowed_email(user.email):
            raise AuthenticationFailed("로그인이 만료되었거나 유효하지 않습니다.")
        return (user, None)

    def authenticate_header(self, request):
        return "Bearer"
