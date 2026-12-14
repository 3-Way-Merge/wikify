"""위키 스키마 조회·생성 서비스."""

from django.db import transaction
from django.db.models import Max

from wiki.locks import advisory_xact_lock
from wiki.models import WikiSchema


def next_revision(name: str) -> int:
    """같은 이름 스키마의 다음 개정 번호. 처음이면 1."""
    latest = WikiSchema.objects.filter(name=name).aggregate(n=Max("revision"))["n"]
    return (latest or 0) + 1


def create_schema(name: str, mode: str, rules_json: dict) -> WikiSchema:
    """새 revision으로 스키마 행을 만든다. 같은 이름의 동시 생성은 이름별로 직렬화한다."""
    with transaction.atomic():
        advisory_xact_lock(f"schema:{name}")
        return WikiSchema.objects.create(
            name=name, mode=mode, revision=next_revision(name), rules_json=rules_json
        )
