import uuid
from datetime import UTC, datetime

import pytest
from django.apps import apps
from django.db import DatabaseError, connection, transaction

NOW = datetime(2026, 12, 7, tzinfo=UTC)

# docs/DB_SPEC.md에서 옮긴 기대값
# columns: {컬럼: Null 허용}, unique: UNIQUE 컬럼 묶음, fk: {컬럼: 대상 테이블}
SCHEMA = {
    "topic": {
        "columns": {
            "id": False,
            "keyword": False,
            "channel": False,
            "exclude_rules": True,
            "is_active": False,
            "created_at": False,
        },
        "unique": [{"keyword", "channel"}],
        "fk": {},
    },
    "source_document": {
        "columns": {
            "id": False,
            "topic_id": True,
            "source_type": False,
            "external_id": False,
            "title": False,
            "original_url": True,
            "collected_at": False,
        },
        "unique": [{"source_type", "external_id"}],
        "fk": {"topic_id": "topic"},
    },
    "source_version": {
        "columns": {
            "id": False,
            "document_id": False,
            "version_no": False,
            "content_hash": False,
            "body_md": False,
            "metadata_json": True,
            "created_at": False,
        },
        "unique": [{"document_id", "version_no"}, {"document_id", "content_hash"}],
        "fk": {"document_id": "source_document"},
    },
    "source_chunk": {
        "columns": {
            "id": False,
            "source_version_id": False,
            "locator": False,
            "body_text": False,
            "ordinal": False,
        },
        "unique": [{"source_version_id", "locator"}],
        "fk": {"source_version_id": "source_version"},
    },
    "wiki_schema": {
        "columns": {
            "id": False,
            "name": False,
            "mode": False,
            "revision": False,
            "rules_json": False,
            "created_at": False,
        },
        "unique": [],
        "fk": {},
    },
    "wiki_page": {
        "columns": {
            "id": False,
            "slug": False,
            "title": False,
            "current_version_no": False,
            "user_edited": False,
            "updated_at": False,
        },
        "unique": [{"slug"}],
        "fk": {},
    },
    "wiki_version": {
        "columns": {
            "id": False,
            "wiki_page_id": False,
            "schema_id": False,
            "version_no": False,
            "body_md": False,
            "sentences_json": False,
            "change_summary": True,
            "author_type": False,
            "metadata_json": False,
            "created_at": False,
        },
        "unique": [{"wiki_page_id", "version_no"}],
        "fk": {"wiki_page_id": "wiki_page", "schema_id": "wiki_schema"},
    },
    "wiki_citation": {
        "columns": {
            "id": False,
            "wiki_version_id": False,
            "sentence_id": False,
            "source_chunk_id": False,
            "quote_text": False,
        },
        "unique": [],
        "fk": {"wiki_version_id": "wiki_version", "source_chunk_id": "source_chunk"},
    },
    "wiki_relation": {
        "columns": {
            "id": False,
            "wiki_version_id": False,
            "target_page_id": False,
            "relation_type": False,
        },
        "unique": [{"wiki_version_id", "target_page_id", "relation_type"}],
        "fk": {"wiki_version_id": "wiki_version", "target_page_id": "wiki_page"},
    },
    "proposal": {
        "columns": {
            "id": False,
            "wiki_page_id": False,
            "base_version_id": False,
            "reason": False,
            "candidate_json": False,
            "status": False,
        },
        "unique": [],
        "fk": {"wiki_page_id": "wiki_page", "base_version_id": "wiki_version"},
    },
    "job": {
        "columns": {
            "id": False,
            "job_type": False,
            "input_hash": False,
            "status": False,
            "result_summary": True,
            "error_message": True,
            "started_at": True,
            "finished_at": True,
            "created_at": False,
        },
        "unique": [],
        "fk": {},
    },
    "llm_credential": {
        "columns": {
            "id": False,
            "provider": False,
            "api_key_encrypted": False,
            "key_hint": True,
            "listed_models": True,
            "main_model": True,
            "light_model": True,
            "created_at": False,
            "updated_at": False,
        },
        "unique": [{"provider"}],
        "fk": {},
    },
    "chat_log": {
        "columns": {
            "id": False,
            "question": False,
            "answer": True,
            "citations_json": True,
            "retrieval_mode": False,
            "latency_ms": True,
            "created_at": False,
        },
        "unique": [],
        "fk": {},
    },
}


def _constraints(table):
    with connection.cursor() as cursor:
        assert table in connection.introspection.table_names(cursor), f"테이블 없음: {table}"
        return connection.introspection.get_constraints(cursor, table).values()


@pytest.mark.django_db
@pytest.mark.parametrize("table", SCHEMA)
def test_table_columns_and_nullability_match_db_spec(table):
    with connection.cursor() as cursor:
        assert table in connection.introspection.table_names(cursor), f"테이블 없음: {table}"
        description = connection.introspection.get_table_description(cursor, table)
    assert {col.name: col.null_ok for col in description} == SCHEMA[table]["columns"]


@pytest.mark.django_db
@pytest.mark.parametrize("table", SCHEMA)
def test_table_unique_constraints_match_db_spec(table):
    actual = {
        frozenset(c["columns"]) for c in _constraints(table) if c["unique"] and not c["primary_key"]
    }
    assert actual == {frozenset(cols) for cols in SCHEMA[table]["unique"]}


@pytest.mark.django_db
@pytest.mark.parametrize("table", SCHEMA)
def test_table_foreign_keys_match_db_spec(table):
    actual = {c["columns"][0]: c["foreign_key"][0] for c in _constraints(table) if c["foreign_key"]}
    assert actual == SCHEMA[table]["fk"]


def _create_source_version():
    document = apps.get_model("collector", "SourceDocument").objects.create(
        source_type="text", external_id="immutable-test", title="원문", collected_at=NOW
    )
    return apps.get_model("collector", "SourceVersion").objects.create(
        document=document, version_no=1, content_hash="0" * 64, body_md="원본", created_at=NOW
    )


def _create_wiki_version():
    page = apps.get_model("wiki", "WikiPage").objects.create(
        slug="immutable-test", title="위키", current_version_no=1, user_edited=False, updated_at=NOW
    )
    schema = apps.get_model("wiki", "WikiSchema").objects.create(
        name="개념 위키", mode="preset", revision=1, rules_json={}, created_at=NOW
    )
    return apps.get_model("wiki", "WikiVersion").objects.create(
        wiki_page=page,
        schema=schema,
        version_no=1,
        body_md="원본",
        sentences_json=[],
        author_type="llm",
        created_at=NOW,
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    "create", [_create_source_version, _create_wiki_version], ids=["source_version", "wiki_version"]
)
def test_immutable_version_rejects_resave(create):
    version = create()
    version.body_md = "수정"
    with pytest.raises(ValueError):
        version.save()
    assert type(version).objects.get(pk=version.pk).body_md == "원본"


CREATE_VERSIONS = pytest.mark.parametrize(
    "create", [_create_source_version, _create_wiki_version], ids=["source_version", "wiki_version"]
)


def _rebuild(version, **overrides):
    # 저장된 행과 같은 PK·필드로 새로 만든 인스턴스(_state.adding이 참)
    fields = {f.attname: getattr(version, f.attname) for f in version._meta.concrete_fields}
    return type(version)(**{**fields, "body_md": "수정", **overrides})


@pytest.mark.django_db
@CREATE_VERSIONS
@pytest.mark.parametrize(
    "save_kwargs",
    [
        {"force_update": True, "update_fields": ["body_md"]},
        {"force_update": True},
        {"update_fields": ["body_md"]},
    ],
    ids=["force_update+update_fields", "force_update", "update_fields"],
)
def test_immutable_version_rejects_forced_update_of_rebuilt_instance(create, save_kwargs):
    version = create()
    with pytest.raises(ValueError):
        _rebuild(version).save(**save_kwargs)
    assert type(version).objects.get(pk=version.pk).body_md == "원본"


@pytest.mark.django_db
@CREATE_VERSIONS
def test_immutable_version_rebuilt_instance_plain_save_fails_without_overwrite(create):
    version = create()
    with pytest.raises((ValueError, DatabaseError)), transaction.atomic():
        _rebuild(version).save()
    assert type(version).objects.get(pk=version.pk).body_md == "원본"


@pytest.mark.django_db
@CREATE_VERSIONS
def test_immutable_version_reloaded_instance_rejects_update_fields(create):
    version = create()
    reloaded = type(version).objects.get(pk=version.pk)
    reloaded.body_md = "수정"
    with pytest.raises(ValueError):
        reloaded.save(update_fields=["body_md"])
    assert type(version).objects.get(pk=version.pk).body_md == "원본"


@pytest.mark.django_db
@CREATE_VERSIONS
def test_immutable_version_allows_inserting_new_instance(create):
    version = create()
    overrides = {"id": uuid.uuid4(), "version_no": 2}
    if hasattr(version, "content_hash"):
        overrides["content_hash"] = "1" * 64
    _rebuild(version, **overrides).save()
    assert type(version).objects.get(pk=overrides["id"]).body_md == "수정"


@pytest.mark.django_db
def test_wiki_version_metadata_json_defaults_to_empty_object():
    version = _create_wiki_version()
    assert type(version).objects.get(pk=version.pk).metadata_json == {}
