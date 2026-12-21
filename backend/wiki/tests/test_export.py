from io import BytesIO
from zipfile import ZipFile

import pytest
from django.core.management import call_command

from wiki.export import _safe_url, export_wiki
from wiki.models import WikiCitation, WikiPage


@pytest.mark.django_db
def test_export_verified_quotes_and_links(tmp_path):
    call_command("loaddata", "demo", verbosity=0)
    page = WikiPage.objects.first()
    target = tmp_path / "문서.md"
    call_command("export_wiki", str(target), "--page-id", str(page.pk))
    body = target.read_text()
    assert "## 출처" in body
    assert "> " in body
    assert "[[" not in body
    output = BytesIO()
    export_wiki(output)
    with ZipFile(output) as vault:
        assert len(vault.namelist()) == WikiPage.objects.count() + 1
        index = vault.read("index.md").decode()
        for item in WikiPage.objects.all():
            name = f"pages/{item.pk}.md"
            assert name in index
            text = vault.read(name).decode()
            assert "[[" not in text
            if item == page:
                assert body.split("## 출처")[-1] == text.split("## 출처")[-1]
    c = WikiCitation.objects.filter(wiki_version__wiki_page=page).first()
    WikiCitation.objects.create(
        wiki_version=c.wiki_version,
        sentence_id=c.sentence_id,
        source_chunk=c.source_chunk,
        quote_text="검증에 실패해야 하는 가짜 인용입니다.",
    )
    with pytest.raises(ValueError, match="인용 불일치"):
        call_command("export_wiki", str(target), "--page-id", str(page.pk))
    assert target.read_text() == body


def test_export_url_filter():
    for url in [
        "file:///private/test",
        "javascript:alert(1)",
        "https://u:p@example.org",
        "https://example.org/?token=x",
        "https://example.org/#access_token=x",
        "https://example.org/v?f=file:///Users/sj/a.md",
        "https://example.org/v?f=%2FUsers%2Fsj%2Fa.md",
        "https://d.example.net/a?Policy=x&Signature=y&Key-Pair-Id=z",
        "https://d.example.net/a#policy=x",
        None,
    ]:
        assert not _safe_url(url)
    for url in ["https://example.org/", "https://example.org/a?page=2#top"]:
        assert url in _safe_url(url)


def _version(title="출처", quote="안전한 인용입니다.", body=None, url=None, page_title="누출"):
    from collector.models import SourceChunk, SourceDocument, SourceVersion
    from wiki.models import WikiSchema, WikiVersion

    doc = SourceDocument.objects.create(
        source_type="text", external_id=title, title=title, original_url=url
    )
    source = SourceVersion.objects.create(
        document=doc, version_no=1, content_hash=title, body_md=quote
    )
    chunk = SourceChunk.objects.create(
        source_version=source, locator="p1", body_text=quote, ordinal=1
    )
    page = WikiPage.objects.create(slug="leak", title=page_title, current_version_no=1)
    version = WikiVersion.objects.create(
        wiki_page=page,
        schema=WikiSchema.objects.first(),
        version_no=1,
        body_md=body or "본문입니다. [^1]",
        sentences_json=[],
        author_type="llm",
    )
    WikiCitation.objects.create(
        wiki_version=version, sentence_id="s1", source_chunk=chunk, quote_text=quote
    )
    return version


LEAKS = [
    ({"quote": "파일은 /srv/data/private.md 에 있습니다."}, "/srv/data"),
    ({"title": "/srv/data/private.md"}, "/srv/data"),
    ({"page_title": "/srv/data/private.md"}, "/srv/data"),
    ({"title": "[/Users/sj/private.md]"}, "/Users/sj"),
    ({"quote": '설정은 "C:\\Users\\sj\\private.md" 입니다.'}, "Users"),
    ({"quote": "경로=/home/sj/private.md 입니다."}, "/home/sj"),
    ({"quote": "경로:/srv/data/private.md"}, "/srv/data"),
    ({"quote": "경로 ~/data/private.md"}, "~/data"),
    ({"quote": "공유 \\\\fileserver\\team\\private.md"}, "fileserver"),
    ({"quote": "https://d.example.net/a?Policy=secret&Key-Pair-Id=K"}, "secret"),
    ({"quote": "https://d.example.net/a#Key-Pair-Id=secret"}, "secret"),
    ({"quote": "https%3A%2F%2Fb.example.org%2Ff%3Ftoken%3Dsecret"}, "secret"),
    ({"quote": "경로 %2Fsrv%2Fdata%2Fprivate.md"}, "%2Fsrv"),
    ({"body": "본문 `/srv/data/private.md` 입니다. [^1]"}, "/srv/data"),
    ({"body": "본문 HTTPS://b.example.org/f?token=secret 입니다. [^1]"}, "secret"),
    ({"quote": "링크 HTTPS://b.example.org/f?X-Amz-Signature=secret"}, "secret"),
]


@pytest.mark.django_db
@pytest.mark.parametrize(("kwargs", "secret"), LEAKS)
def test_export_blocks_local_paths_and_signed_urls(kwargs, secret):
    from wiki.export import markdown

    call_command("loaddata", "demo", verbosity=0)
    version = _version(**kwargs)
    with pytest.raises(ValueError, match=r"로컬 경로|비공개 링크") as error:
        markdown(version, {})
    assert secret not in str(error.value)
    with pytest.raises(ValueError, match=r"로컬 경로|비공개 링크"):
        export_wiki(BytesIO())


@pytest.mark.django_db
def test_export_keeps_safe_links_paths_and_code():
    from wiki.export import markdown

    call_command("loaddata", "demo", verbosity=0)
    body = (
        "링크 http://localhost:8000/api/jobs/1/ https://example.org/srv/a_b.md"
        " 와 `x = 1/2` 입니다. [^1]\n\n```\nand/or\n```"
    )
    version = _version(
        title="notes/sub/a_b.md",
        quote="https://example.org/a_b 와 and/or 2026/12/20 읽기/쓰기",
        body=body,
        url="https://example.org/doc#section-2",
    )
    text = markdown(version, {})
    assert body in text
    assert "[원문 보기](<https://example.org/doc#section-2>)" in text
    assert "https://example.org/a\\_b" in text
