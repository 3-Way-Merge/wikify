import pytest
from django.core.management import call_command
from django.db import transaction

from wiki.models import WikiCitation, WikiPage, WikiRelation, WikiVersion


@pytest.fixture
def history(db):
    call_command("loaddata", "demo", verbosity=0)
    # demo에는 관계 행이 없어 하나 만든다
    version = WikiVersion.objects.order_by("id").first()
    target = WikiPage.objects.exclude(pk=version.wiki_page_id).order_by("id").first()
    WikiRelation.objects.create(wiki_version=version, target_page=target, relation_type="broader")


@pytest.mark.parametrize(
    ("model", "field"),
    [
        (WikiVersion, "change_summary"),
        (WikiCitation, "quote_text"),
        (WikiRelation, "relation_type"),
    ],
)
def test_history_rows_reject_bulk_update_and_delete(history, model, field):
    # 불변식 2: save()만 막으면 QuerySet.update()·delete()·bulk_update()로 이력을 고칠 수 있다
    rows = model.objects.all()
    before = list(rows.values())
    assert before

    with pytest.raises(ValueError, match="immutable"):
        rows.update(**{field: "x"})
    with pytest.raises(ValueError, match="immutable"):
        rows.delete()
    row = rows.first()
    setattr(row, field, "x")
    # bulk_update는 savepoint 없는 atomic 안에서 실패하므로 savepoint로 감싸 트랜잭션을 지킨다
    with pytest.raises(ValueError, match="immutable"), transaction.atomic():
        model.objects.bulk_update([row], [field])

    assert list(model.objects.all().values()) == before


def test_wiki_version_instance_cannot_be_deleted(history):
    version = WikiVersion.objects.order_by("id").first()

    with pytest.raises(ValueError, match="immutable"):
        version.delete()

    assert WikiVersion.objects.filter(pk=version.pk).exists()
