import hmac

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import JsonResponse
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import BasePermission

DEMO_USERNAME = "demo@local"


class LocalTokenMiddleware:
    """데스크톱 sidecar에서 `X-Wikify-Local-Token` 헤더를 요구한다. 토큰이 비면 꺼진다."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        expected = settings.WIKIFY_LOCAL_TOKEN
        if expected:
            given = request.headers.get("X-Wikify-Local-Token", "")
            # bytes로 비교해야 비ASCII 헤더가 TypeError(500)를 내지 않는다
            if not hmac.compare_digest(given.encode(), expected.encode()):
                return JsonResponse(
                    {
                        "error_code": "UNAUTHORIZED",
                        "message": "유효한 로컬 토큰이 필요합니다.",
                        "detail": {},
                    },
                    status=401,
                )
        return self.get_response(request)


class DevBypassAuthentication(BaseAuthentication):
    """DEV_BYPASS_AUTH=true면 시드 유저 demo@local로 인증한다. 아니면 아무도 인증하지 않는다."""

    def authenticate(self, request):
        if not settings.DEV_BYPASS_AUTH:
            return None
        user, _ = get_user_model().objects.get_or_create(
            username=DEMO_USERNAME, defaults={"email": DEMO_USERNAME}
        )
        return (user, None)

    def authenticate_header(self, request):
        # 헤더가 있어야 DRF가 미인증을 403이 아니라 401로 응답한다
        return "Bearer"


def has_internal_token(request) -> bool:
    """`X-Internal-Token`이 `INTERNAL_API_TOKEN`과 같은지. 설정이 비어 있으면 항상 거부한다."""
    expected = settings.INTERNAL_API_TOKEN
    given = request.headers.get("X-Internal-Token", "")
    # bytes로 비교해야 비ASCII 헤더가 TypeError(500)를 내지 않는다
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


class InternalTokenRequired(BasePermission):
    """Airflow 전용 내부 엔드포인트 (docs/SPEC.md §5). 사용자 인증과 상관없이 토큰을 요구한다."""

    def has_permission(self, request, view):
        if not has_internal_token(request):
            # 직접 던져야 DEV_BYPASS_AUTH로 인증된 요청도 403이 아니라 계약 문구의 401이 된다
            raise NotAuthenticated("유효한 내부 인증 토큰이 필요합니다.")
        return True


class HasInternalToken(BasePermission):
    """`IsAuthenticated | HasInternalToken`처럼 사용자 인증의 대안으로 쓴다."""

    def has_permission(self, request, view):
        return has_internal_token(request)
