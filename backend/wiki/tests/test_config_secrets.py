import pytest
from django.core.exceptions import ImproperlyConfigured

from wiki.tests.test_config_smoke import _fresh_settings

SECRET_PLACEHOLDER = "replace-me-with-a-secure-secret-key"


@pytest.mark.parametrize(
    ("env", "named"),
    [
        ({"DJANGO_SECRET_KEY": SECRET_PLACEHOLDER}, "DJANGO_SECRET_KEY"),
        ({"INTERNAL_API_TOKEN": "replace-me"}, "INTERNAL_API_TOKEN"),
        ({"INTERNAL_API_TOKEN": " replace-me "}, "INTERNAL_API_TOKEN"),
    ],
)
def test_production_refuses_env_example_placeholders(monkeypatch, env, named):
    with pytest.raises(ImproperlyConfigured, match=named):
        _fresh_settings(monkeypatch, DJANGO_DEBUG="false", **env)


def test_production_refuses_dev_bypass_auth(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="DEV_BYPASS_AUTH"):
        _fresh_settings(
            monkeypatch,
            DJANGO_DEBUG="false",
            INTERNAL_API_TOKEN="a-real-internal-token",
            DEV_BYPASS_AUTH="true",
        )
    assert _fresh_settings(monkeypatch, DJANGO_DEBUG="true", DEV_BYPASS_AUTH="true").DEV_BYPASS_AUTH
    # 데스크톱 sidecar는 로컬 토큰이 모든 요청을 막아 단일 사용자 우회를 허용한다
    sidecar = _fresh_settings(
        monkeypatch,
        DJANGO_DEBUG="false",
        INTERNAL_API_TOKEN="a-real-internal-token",
        DEV_BYPASS_AUTH="true",
        WIKIFY_LOCAL_TOKEN="t",
    )
    assert sidecar.WIKIFY_LOCAL_TOKEN == "t"


def test_local_debug_and_real_secrets_still_start(monkeypatch):
    # 로컬은 .env.example 그대로(DJANGO_DEBUG=true) 뜬다
    local = _fresh_settings(
        monkeypatch,
        DJANGO_DEBUG="true",
        DJANGO_SECRET_KEY=SECRET_PLACEHOLDER,
        INTERNAL_API_TOKEN="replace-me",
    )
    assert local.DEBUG is True
    prod = _fresh_settings(
        monkeypatch,
        DJANGO_DEBUG="false",
        DJANGO_SECRET_KEY="a-real-secret-" + "x" * 40,
        INTERNAL_API_TOKEN="a-real-internal-token",
    )
    assert prod.INTERNAL_API_TOKEN == "a-real-internal-token"
