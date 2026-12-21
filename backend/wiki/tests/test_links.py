from wiki.compiler.links import link_titles

TITLES = {
    "rag": "RAG (검색 증강 생성)",
    "embedding": "임베딩",
    "hybrid-search": "하이브리드 검색",
    "search": "검색",
}


def test_first_occurrence_of_title_is_linked_once():
    body = "## 개요\n청크를 임베딩해 저장한다.[^1] 임베딩은 벡터다.[^2]"

    assert link_titles(body, TITLES, "doc") == (
        "## 개요\n청크를 [[embedding|임베딩]]해 저장한다.[^1] 임베딩은 벡터다.[^2]"
    )


def test_longer_title_wins_and_alias_matches():
    body = "RAG에는 하이브리드 검색을 쓴다.[^1]"

    assert link_titles(body, TITLES, "doc") == (
        "[[rag|RAG]]에는 [[hybrid-search|하이브리드 검색]]을 쓴다.[^1]"
    )


def test_heading_code_self_and_existing_links_are_skipped():
    body = "## 임베딩\n`임베딩` 과 [[embedding|임베딩 모델]] 설명.[^1]"

    assert link_titles(body, TITLES, "doc") == body
    assert link_titles("임베딩 설명.[^1]", TITLES, "embedding") == "임베딩 설명.[^1]"


def test_link_to_unknown_slug_keeps_display_text_only():
    body = "[[unknown|모르는 문서]]와 [[ghost]] 설명.[^1]"

    assert link_titles(body, TITLES, "doc") == "모르는 문서와 ghost 설명.[^1]"


def test_title_right_before_marker_is_not_linked():
    # [[embedding|임베딩]][^1] 이 되면 [^1]이 출처 마커로 읽히지 않는다
    assert link_titles("핵심은 임베딩[^1]", TITLES, "doc") == "핵심은 임베딩[^1]"


def test_titles_inside_urls_markdown_links_and_longer_words_are_skipped():
    titles = {"java": "Java", "embedding": "임베딩"}
    body = "[임베딩 글](https://example.com/임베딩) JavaScript와 Java를 쓴다.[^1]"

    assert link_titles(body, titles, "doc") == (
        "[임베딩 글](https://example.com/임베딩) JavaScript와 [[java|Java]]를 쓴다.[^1]"
    )
