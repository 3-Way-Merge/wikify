"""Django settings for the Universal LLM Wiki & Dreaming backend."""

import math
import os
import re
from datetime import datetime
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


def _parse_local_source_roots(name: str) -> dict[str, str]:
    roots: dict[str, str] = {}
    for index, item in enumerate(_parse_csv(name), start=1):
        folder_id, _, path = (part.strip() for part in item.partition("="))
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", folder_id)
            or not os.path.isabs(path)
            or folder_id in roots
        ):
            # 경로 값은 메시지에 넣지 않는다(호스트·컨테이너 경로 노출 방지)
            raise ImproperlyConfigured(
                f"{name} item {index} must be '<folder_id>=<absolute path>'."
            )
        roots[folder_id] = path
    return roots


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
    "config.authentication.LocalTokenMiddleware",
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

# SoT: sqlite(기본, 데스크톱 단독 실행) | postgres(비교·개발용, docs/adr/0006)
DB = os.environ.get("DB", "sqlite")
if DB not in ("sqlite", "postgres"):
    raise ImproperlyConfigured("DB must be 'sqlite' or 'postgres'.")
# 상대 경로는 저장소 루트 기준이다(LOCAL_MEDIA_ROOT와 같음). 데스크톱은 앱 데이터 폴더 절대 경로
SQLITE_PATH = BASE_DIR.parent / os.environ.get("SQLITE_PATH", "./backend/wikify.sqlite3")
if DB == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": SQLITE_PATH,
            "OPTIONS": {
                # 트랜잭션 시작에 쓰기 잠금을 잡아 쓰기를 직렬화한다. SQLite는 select_for_update를
                # 무시하므로 이것이 409 동시 편집 보호와 Job 중복 방지를 대신한다
                "transaction_mode": "IMMEDIATE",
                "init_command": "PRAGMA journal_mode=WAL",
            },
            # 메모리 테스트 DB(공유 캐시)는 스레드 경합에서 기다리지 않고 'table is locked'로 끝난다
            "TEST": {"NAME": SQLITE_PATH.with_name(f"test_{SQLITE_PATH.name}")},
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "llm_wiki"),
            "USER": os.environ.get("POSTGRES_USER", "llm_wiki"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
            "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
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
    # httpx는 요청 URL을 쿼리의 토큰까지 INFO로 남긴다. 셸이 `?` 뒤를 가리는 데스크톱에서만 켠다
    "loggers": {"httpx": {"level": "INFO" if os.environ.get("WIKIFY_LOCAL_TOKEN") else "WARNING"}},
}

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "config.authentication.DevBypassAuthentication",
        "collector.auth.authentication.BearerTokenAuthentication",
    ],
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
# 데스크톱 sidecar 전용 로컬 토큰. 비우면 꺼짐
WIKIFY_LOCAL_TOKEN = os.environ.get("WIKIFY_LOCAL_TOKEN", "")
# 운영에서 우회가 켜지면 아무나 demo@local이 되고, 401이 안 나서 알아챌 신호도 없다.
# 데스크톱은 로컬 토큰이 모든 요청을 막으므로 단일 사용자 우회를 허용한다
if not DEBUG and DEV_BYPASS_AUTH and not WIKIFY_LOCAL_TOKEN:
    raise ImproperlyConfigured("DEV_BYPASS_AUTH=true is not allowed with DJANGO_DEBUG=false.")
# Google 로그인 (T14). 허용 목록이 비면 아무도 로그인하지 못한다
GOOGLE_OAUTH_CLIENT_ID = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "")
GOOGLE_OAUTH_CLIENT_SECRET = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "")
AUTH_ALLOWED_EMAILS = [email.lower() for email in _parse_csv("AUTH_ALLOWED_EMAILS")]

INTERNAL_API_TOKEN = os.environ.get("INTERNAL_API_TOKEN", "")

# 서버 LLM 키 하나 (접두사 S16=GMS, sk-ant-, AIza, sk-proj- 에서 공급자·주소·임베딩 결정)
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "")  # 컴파일·Dreaming·RAG 답변
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "")  # ES 색인·질의 임베딩
EMBEDDING_DIM = int(os.environ.get("EMBEDDING_DIM", "768"))
# api: LLM_API_KEY 공급자 임베딩, local: 내장 Qwen3-Embedding-0.6B(ONNX)
EMBEDDING_BACKEND = os.environ.get("EMBEDDING_BACKEND", "api")
if EMBEDDING_BACKEND not in ("api", "local"):
    raise ImproperlyConfigured("EMBEDDING_BACKEND must be 'api' or 'local'.")

# sqlite(기본, FTS5 + numpy) | elasticsearch(비교·개발용) | db(단위 테스트용 메모리 BM25)
SEARCH_BACKEND = os.environ.get("SEARCH_BACKEND", "sqlite")
# SoT에서 언제든 다시 만드는 파생 색인이라 SoT와 다른 파일에 둔다
SEARCH_SQLITE_PATH = SQLITE_PATH.with_name("search.sqlite3")
ES_URL = os.environ.get("ES_URL", "http://localhost:9200")
ES_INDEX_NAME = os.environ.get("ES_INDEX_NAME", "wiki_sections")
# 챗봇 1차 보류 관문 (docs/SPEC.md §7.3). 비어 있으면 None이고, 챗봇은 모든 질문을 보류한다
RAG_SCORE_THRESHOLD_KEYWORD = _parse_float_or_none("RAG_SCORE_THRESHOLD_KEYWORD")
RAG_SCORE_THRESHOLD_VECTOR = _parse_float_or_none("RAG_SCORE_THRESHOLD_VECTOR")

# 상대 경로는 .env.example처럼 저장소 루트 기준이다(실행 위치와 무관). 절대 경로는 그대로 쓴다
LOCAL_MEDIA_ROOT = str(BASE_DIR.parent / os.environ.get("LOCAL_MEDIA_ROOT", "./backend/media"))

# 로컬 폴더 수집 (docs/SPEC.md §7.1). "<폴더ID>=<컨테이너 안 절대 경로>"를 쉼표로 잇는다.
# 비우면 꺼짐
LOCAL_SOURCE_ROOTS = _parse_local_source_roots("LOCAL_SOURCE_ROOTS")  # 입력 순서 유지
LOCAL_SOURCE_MAX_FILES = 100  # 한 번의 가져오기에서 읽을 파일 수 상한
LOCAL_SOURCE_MAX_TOTAL_BYTES = 20 * 1024 * 1024  # 한 번의 가져오기에서 읽을 합계 바이트 상한

# Dreaming 후보 문맥 토큰 예산 & 문서 다듬기(Compaction) 임계값 (docs/SPEC.md §8.2)
WIKI_DREAMING_MAX_CANDIDATE_CHARS = int(os.environ.get("WIKI_DREAMING_MAX_CANDIDATE_CHARS", "2000"))
WIKI_COMPACTION_VERSION_THRESHOLD = int(os.environ.get("WIKI_COMPACTION_VERSION_THRESHOLD", "5"))
WIKI_COMPACTION_CHAR_THRESHOLD = int(os.environ.get("WIKI_COMPACTION_CHAR_THRESHOLD", "4000"))

# 일일 자동 실행과 Notion 재조회 (docs/SPEC.md §1, docs/adr/0009). 데스크톱 sidecar에서만 예약한다
WIKIFY_AUTO_DREAMING = _parse_bool("WIKIFY_AUTO_DREAMING")
try:
    WIKIFY_DREAMING_TIME_KST = datetime.strptime(
        os.environ.get("WIKIFY_DREAMING_TIME_KST", "").strip() or "02:00", "%H:%M"
    ).time()
except ValueError as exc:
    raise ImproperlyConfigured("WIKIFY_DREAMING_TIME_KST must be HH:MM.") from exc
# 비우면 SQLITE_PATH 옆 topics/ (collector/topic/services.py topic_markdown_root)
TOPIC_MARKDOWN_ROOT = os.environ.get("TOPIC_MARKDOWN_ROOT", "")
NOTION_API_TOKEN = os.environ.get("NOTION_API_TOKEN", "")
