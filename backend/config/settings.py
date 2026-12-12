"""Django settings for the Universal LLM Wiki & Dreaming backend."""

import math
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR.parent / ".env", override=False)


def _parse_bool(name: str) -> bool:
    return os.environ.get(name, "") == "true"


def _parse_float_or_none(name: str) -> float | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    value = float(raw)
    # NaN·무한대와 비교하면 답이 늘 같아 보류 판정이 꺼지거나 고정되므로 기동 때 막는다
    if not math.isfinite(value):
        raise ImproperlyConfigured(f"{name} must be a finite number.")
    return value


def _parse_csv(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY.strip():
    raise ImproperlyConfigured("DJANGO_SECRET_KEY environment variable must be set and non-empty.")

DEBUG = _parse_bool("DJANGO_DEBUG")

# .env.example의 자리표시자를 그대로 둔 운영 배포는 기동하지 않는다. 누구나 아는 값이라 세션 서명과
# 내부 API(Dreaming 실행·Job 조회)가 열린다. 로컬은 .env.example이 DJANGO_DEBUG=true라 해당 없음
_ENV_EXAMPLE_PLACEHOLDERS = {
    "DJANGO_SECRET_KEY": "replace-me-with-a-secure-secret-key",
    "INTERNAL_API_TOKEN": "replace-me",
}
_left_as_placeholder = [
    name
    for name, placeholder in _ENV_EXAMPLE_PLACEHOLDERS.items()
    if os.environ.get(name, "").strip() == placeholder
]
if not DEBUG and _left_as_placeholder:
    raise ImproperlyConfigured(
        f"{', '.join(_left_as_placeholder)} still hold the .env.example placeholder; "
        "set real secrets before running with DJANGO_DEBUG=false."
    )
ALLOWED_HOSTS = _parse_csv("DJANGO_ALLOWED_HOSTS")
CORS_ALLOWED_ORIGINS = _parse_csv("CORS_ALLOWED_ORIGINS")
CSRF_TRUSTED_ORIGINS = _parse_csv("CSRF_TRUSTED_ORIGINS")

# 운영에서는 Nginx가 HTTPS를 끝내고 HTTP로 넘긴다. 프록시가 붙인 X-Forwarded-Proto로 https 요청임을
# 알아야 페이지네이션 next·previous 같은 절대 URL이 https로 만들어진다(혼합 콘텐츠 차단 방지).
# 프록시 없이 이 헤더를 믿으면 클라이언트가 위조할 수 있으므로 프록시 뒤에서만 켠다
if _parse_bool("DJANGO_BEHIND_HTTPS_PROXY"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "corsheaders",
    "collector",
    "wiki",
    "search_rag",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "llm_wiki"),
        "USER": os.environ.get("POSTGRES_USER", "llm_wiki"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "postgres"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}

TIME_ZONE = "UTC"
USE_TZ = True

STATIC_URL = "static/"
FIXTURE_DIRS = [BASE_DIR / "seeds"]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# 컨테이너 로그(docker logs)로 모으도록 모든 로그를 stdout에 남긴다.
# Job 실패·재색인 건너뜀·Dreaming 원문 실패 경고가 여기에 나온다
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "plain",
        }
    },
    "root": {"handlers": ["stdout"], "level": "INFO"},
}

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_AUTHENTICATION_CLASSES": ["config.authentication.DevBypassAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "EXCEPTION_HANDLER": "config.exceptions.api_exception_handler",
}

SPECTACULAR_SETTINGS = {
    # API 문서는 인증 없이 공개한다.
    # 인증을 끄지 않으면 DEV_BYPASS_AUTH=true일 때 문서 요청마다 DB를 읽는다
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
    "SERVE_AUTHENTICATION": [],
}

USE_MOCK_LLM = _parse_bool("USE_MOCK_LLM")
DEV_BYPASS_AUTH = _parse_bool("DEV_BYPASS_AUTH")

INTERNAL_API_TOKEN = os.environ.get("INTERNAL_API_TOKEN", "")
FERNET_KEY = os.environ.get("FERNET_KEY", "")

# LLM과 임베딩은 공급자가 달라(예: Anthropic · Google) 키를 따로 둔다
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "anthropic")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
# 비우면 공급자 기본 주소. 사내 게이트웨이(예: SSAFY GMS)를 거칠 때만 채운다
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "claude-sonnet-5-5")
LLM_LIGHT_MODEL = os.environ.get("LLM_LIGHT_MODEL", "claude-haiku-5-5")
EMBEDDING_PROVIDER = os.environ.get("EMBEDDING_PROVIDER", "google_genai")
EMBEDDING_API_KEY = os.environ.get("EMBEDDING_API_KEY", "")
EMBEDDING_BASE_URL = os.environ.get("EMBEDDING_BASE_URL", "")
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "gemini-embedding-2")
EMBEDDING_DIM = int(os.environ.get("EMBEDDING_DIM", "768"))

SEARCH_BACKEND = os.environ.get("SEARCH_BACKEND", "elasticsearch")
ES_URL = os.environ.get("ES_URL", "http://elasticsearch:9200")
ES_INDEX_NAME = os.environ.get("ES_INDEX_NAME", "wiki_sections")
# 챗봇 1차 보류 관문 (docs/SPEC.md §7.3). 비어 있으면 None이고, 챗봇은 모든 질문을 보류한다
RAG_SCORE_THRESHOLD_KEYWORD = _parse_float_or_none("RAG_SCORE_THRESHOLD_KEYWORD")
RAG_SCORE_THRESHOLD_VECTOR = _parse_float_or_none("RAG_SCORE_THRESHOLD_VECTOR")

# 상대 경로는 .env.example처럼 저장소 루트 기준이다(실행 위치와 무관). 절대 경로는 그대로 쓴다
LOCAL_MEDIA_ROOT = str(BASE_DIR.parent / os.environ.get("LOCAL_MEDIA_ROOT", "./backend/media"))
