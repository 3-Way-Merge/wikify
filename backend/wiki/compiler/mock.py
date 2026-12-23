"""USE_MOCK_LLM=true일 때 쓰는 결정론적 모의 LLM.

외부 LLM 호출 없이 입력 원문만으로 출처 검증을 통과하는 위키 출력을 만든다(테스트용).
실제 시연은 BYOK API 키(`USE_MOCK_LLM=false`)로 실행한다.
"""

import re

from wiki.compiler.output import (
    LlmCitation,
    LlmCompileResult,
    LlmDreamingOp,
    LlmDreamingResult,
    LlmDreamingUpdate,
    LlmPage,
    LlmSentence,
)
from wiki.models import WikiPage
from wiki.validator.citations import MIN_QUOTE_LEN

FIRST_SENTENCE = re.compile(r".+?[.!?。](?=\s|$)", re.S)


def _first_sentence(text: str) -> str:
    m = FIRST_SENTENCE.match(text.strip())
    return m.group() if m else text.strip()


def compile_result(sources, rules: dict) -> LlmCompileResult:
    """원문 문서마다 제목 청크를 뺀 앞 청크 3개의 첫 문장을 인용한 위키 문서를 만든다."""
    return LlmCompileResult(pages=_mechanical_pages(sources, rules))


def _mechanical_pages(sources, rules: dict) -> list[LlmPage]:
    section = (rules.get("sections") or ["개요"])[0]
    pages = []
    for document, chunks in sources:
        picked = [
            (chunk, _first_sentence(chunk.body_text))
            for chunk in chunks
            if not chunk.body_text.lstrip().startswith("#")
        ]
        picked = [(c, s) for c, s in picked if len(s) >= MIN_QUOTE_LEN][:3]
        if not picked:
            continue
        sentences = [
            LlmSentence(
                sentence_id=f"s{i}",
                text=" ".join(quote.split()),
                citations=[LlmCitation(source_chunk_id=str(chunk.id), quote_text=quote)],
            )
            for i, (chunk, quote) in enumerate(picked, 1)
        ]
        body = " ".join(f"{s.text}[^{i}]" for i, s in enumerate(sentences, 1))
        pages.append(
            LlmPage(
                title=document.title,
                slug=f"doc-{document.id.hex[-8:]}",
                change_summary=f"{document.title} 요약 (모의 LLM)",
                body_md=f"## {section}\n{body}",
                sentences=sentences,
                category=None,
                supplement_md=(
                    f"{document.title}에 대한 모의 보충 설명입니다. 원문에 없는 내용입니다."
                    if rules.get("summary_depth") == "enriched"
                    else ""
                ),
            )
        )
    return pages


def dreaming_result(document, chunks, candidates) -> LlmDreamingResult:
    """후보 1위 문서 끝에 첫 문장을 보강(add)하고, 후보가 없으면 무관으로 본다."""
    picked = _mechanical_pages([(document, chunks)], {})
    if not candidates or not picked:
        return LlmDreamingResult(relevant=False, updates=[], new_pages=[])
    first = picked[0].sentences[0]
    op = LlmDreamingOp(
        op="add", sentence_id=None, section_title=None, text=first.text, citations=first.citations
    )
    update = LlmDreamingUpdate(
        slug=candidates[0].slug, change_summary=f"{document.title} 내용 보강 (모의 LLM)", ops=[op]
    )
    return LlmDreamingResult(relevant=True, updates=[update], new_pages=[])


def compaction_result(
    page: WikiPage, current, sources, rules: dict, protected=()
) -> LlmCompileResult:
    """문서 다듬기(Compaction) 모의 출력: 연결된 원문 청크로 스키마 목차에 맞춰 재구성한다.

    사용자 수정 문장(`protected`)은 앞에 글자 그대로 두고 받은 출처를 단다.
    """
    sections = rules.get("sections") or ["개요"]
    kept = [(p["text"], [LlmCitation(**c) for c in p["citations"]]) for p in protected]
    picked = []
    seen_texts = {text for text, _ in kept}
    for _, chunks in sources:
        for chunk in chunks:
            if chunk.body_text.lstrip().startswith("#"):
                continue
            sentence = " ".join(_first_sentence(chunk.body_text).split())
            if len(sentence) < MIN_QUOTE_LEN or sentence in seen_texts:
                continue
            seen_texts.add(sentence)
            picked.append(
                (sentence, [LlmCitation(source_chunk_id=str(chunk.id), quote_text=sentence)])
            )
            if len(picked) >= 5:
                break
        if len(picked) >= 5:
            break
    picked = kept + picked
    if not picked:
        return LlmCompileResult(pages=[])
    sentences = [
        LlmSentence(sentence_id=f"s{i}", text=text, citations=citations)
        for i, (text, citations) in enumerate(picked, 1)
    ]
    # 링크로 끝나는 사용자 문장은 `]` 바로 뒤 마커가 인식되지 않으므로 한 칸 띄운다
    marked = [
        f"{s.text}{' ' if s.text.endswith(']') else ''}[^{i}]" for i, s in enumerate(sentences, 1)
    ]
    if len(sentences) > 1 and len(sections) > 1:
        body = f"## {sections[0]}\n{marked[0]}\n\n## {sections[1]}\n" + " ".join(marked[1:])
    else:
        body = f"## {sections[0]}\n" + " ".join(marked)
    category = (current.metadata_json or {}).get("category")
    return LlmCompileResult(
        pages=[
            LlmPage(
                title=page.title,
                slug=page.slug,
                change_summary=f"{page.title} 문서 다듬기 및 재구성 (모의 LLM)",
                body_md=body,
                sentences=sentences,
                category=category,
            )
        ]
    )
