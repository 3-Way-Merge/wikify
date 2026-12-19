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
        None,
    ]:
        assert not _safe_url(url)
    assert "https://example.org/" in _safe_url("https://example.org/")
