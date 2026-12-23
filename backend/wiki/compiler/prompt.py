"""컴파일·Dreaming·Compaction 프롬프트 (docs/SPEC.md §8.1·§8.2·§8.3)."""

import json
import re

from wiki.schema.rules import RulesJson
from wiki.sentences import split_sections

# 과거 스키마 행에 없는 키는 RulesJson 기본값으로 채워 프롬프트에 항상 드러낸다
RULE_DEFAULTS = {
    name: field.default for name, field in RulesJson.model_fields.items() if not field.is_required()
}


def chunk_aliases(chunks) -> tuple[dict[str, str], dict[str, str]]:
    """청크 순서대로 짧은 별칭(c1, c2, ...)과 실제 UUID 사이의 양방향 맵을 만든다."""
    id_to_alias: dict[str, str] = {}
    alias_to_id: dict[str, str] = {}
    for chunk in chunks:
        cid = str(chunk.id)
        if cid in id_to_alias:
            continue
        alias = f"c{len(id_to_alias) + 1}"
        id_to_alias[cid] = alias
        alias_to_id[alias] = cid
    return id_to_alias, alias_to_id


def resolve_chunk_id(raw_id: str, alias_to_id: dict[str, str] | None) -> str:
    """LLM이 반환한 짧은 별칭(c1, `[chunk c1]` 등)을 실제 청크 UUID로 되돌린다."""
    cleaned = str(raw_id).strip()
    if not alias_to_id:
        return cleaned
    key = cleaned.lower()
    if key in alias_to_id:
        return alias_to_id[key]
    stripped = re.sub(r"^\[?\s*chunk\s+([^\s\]]+)\s*\]?$", r"\1", key)
    return alias_to_id.get(stripped, cleaned)


# 컴파일·Compaction이 같은 문구를 쓰도록 한곳에 둔다
SCHEMA_STYLE = """- body_md 소제목은 스키마 section_mode를 따른다.
  fixed면 sections를 순서대로 H2(`## `) 소제목으로 쓰고, auto_keywords면 원문과 focus_keywords에서
  뽑은 핵심 키워드로 H2 소제목(목차)을 만들고 sections는 참고만 한다. 근거가 없는 소제목은 생략한다.
- focus_keywords가 있으면 그 키워드를 우선 개념·소제목으로 다룬다.
- summary_depth에 따라 분량을 정한다. concise는 핵심 사실만 간결히, balanced는 핵심과 주요 근거를
  균형 있게(기본), detailed는 세부 수치·조건·예시를 보존한다. enriched는 detailed보다 더 상세히
  원문의 배경·이유·조건·예시를 빠짐없이 body_md에 풀어 쓴다.
- 어떤 summary_depth에서도 출처 규칙은 같다. quote_text는 청크 본문에서 10자 이상을 글자 그대로
  복사한다(청크가 10자 미만이면 청크 전체).
"""

# 컴파일·Dreaming·Compaction이 같은 본문 문법을 쓰도록 한곳에 둔다.
# 규칙의 기준은 wiki/sentences.py `MARKER`와 wiki/validator/citations.py `verify_page`다
BODY_GRAMMAR = """- 모든 문장 끝에 출처 마커 [^n]을 붙인다(n은 문서 안에서 1부터, 예: ...이다.[^1]).
  소제목, 코드 블록, 표의 머리줄·구분선을 뺀 모든 줄(목록 항목·표의 데이터 행 포함)은 마커로 끝난다.
- 마커 [^n]마다 sentences에 sentence_id "s{n}"인 항목을 하나 넣고, text에는 그 문장을,
  citations에는 근거를 넣는다. 근거가 여럿이면 citations에 여러 개를 넣는다.
- `^` 없는 [1]은 마커가 아니라 글자다(원문·기존 본문에 보이는 [1]도 글자다).
  `[^1]: ...` 같은 각주 정의 줄은 쓰지 않는다.
- 마커는 `]` 바로 뒤에 쓰지 않는다([^1][^2]나 [[slug]][^1] 금지).
"""

# 원문 밖 보충(supplement_md) 규칙. body_md의 "원문에 없는 내용은 쓰지 않는다"의 유일한 예외다
SUPPLEMENT = """- supplement_md는 summary_depth가 enriched일 때만 쓰고, 그 밖에는 빈 문자열("")로
  둔다. enriched면 원문에 없지만 이해를 돕는 배경지식·용어 설명·주의점을 마크다운으로 짧게 쓴다.
  body_md와 원문을 되풀이하지 않고, 확실하지 않은 내용은 쓰지 않으며,
  [^n] 마커와 소제목을 쓰지 않는다.
  supplement_md는 출처 검증을 받지 않는 별도 칸이다. 원문에 있는 내용은 반드시 body_md에 쓴다.
"""

SYSTEM = (
    """너는 원문 노트를 개념별 위키 문서로 정리하는 편집자다.
아래 규칙을 지켜 pages 목록으로 답한다.
- 원문을 스키마의 classification_criteria 단위로 나눠 위키 문서를 만든다.
"""
    + SCHEMA_STYLE
    + BODY_GRAMMAR
    + """\
- source_chunk_id는 아래 `[chunk c1]`, `[chunk c2]`, ...의 짧은 id(예: `c1`) 중 하나만 쓴다.
  quote_text는 그 청크 본문에서 10자 이상을 글자 그대로 복사한다(청크가 10자 미만이면 청크 전체).
  body_md에는 원문에 없는 내용을 쓰지 않는다(어떤 summary_depth에서도 같다).
"""
    + SUPPLEMENT
    + """\
- slug는 영문 소문자·숫자를 하이픈으로 이은 문자열이다(예: hybrid-search).
  기존 문서와 같은 개념이면 그 slug를 그대로 쓰고, 기존 본문을 바탕으로 새 내용을 더해 다시 쓴다.
- 다른 위키 문서를 언급하면 [[slug|표시제목]]으로 링크한다.
- category는 스키마 categories의 name 중 하나이거나 null이다.
- preserve_questions가 true면 원문의 미해소 질문도 출처 마커를 달아 본문에 남긴다."""
)


def build_messages(
    rules: dict,
    sources,
    pages,
    related_bodies: dict[str, str],
    id_to_alias: dict[str, str] | None = None,
):
    """`sources`는 (원문 문서, 청크 목록) 쌍, `pages`는 기존 WikiPage 목록이다."""
    if id_to_alias is None:
        id_to_alias, _ = chunk_aliases([c for _, chunks in sources for c in chunks])
    parts = [
        "## 스키마 규칙\n" + json.dumps({**RULE_DEFAULTS, **rules}, ensure_ascii=False),
        "## 기존 위키 문서 (slug | 제목)\n"
        + ("\n".join(f"{p.slug} | {p.title}" for p in pages) or "(없음)"),
    ]
    for slug, body in related_bodies.items():
        parts.append(f"## 기존 문서 본문: {slug}\n{body}")
    for document, chunks in sources:
        chunk_lines = "\n".join(f"[chunk {id_to_alias[str(c.id)]}]\n{c.body_text}" for c in chunks)
        parts.append(f"## 원문: {document.title}\n{chunk_lines}")
    return [("system", SYSTEM), ("human", "\n\n".join(parts))]


COMPILE_REPAIR = "아래 문서가 출처 검증에 실패했다. 오류를 고쳐 같은 slug의 문서만 다시 출력하라."
DREAMING_REPAIR = (
    "아래 응답이 검증에 실패했다. 오류를 고친 전체 응답(relevant·updates·new_pages)을 다시 "
    "출력하라. 오류가 없는 항목은 그대로 둔다."
)


def build_repair_messages(
    messages, failed: list[tuple[dict, list[str]]], instruction=COMPILE_REPAIR
):
    """검증에 실패한 출력과 오류를 보여 주고 다시 쓰게 한다."""
    report = "\n\n".join(
        json.dumps(page, ensure_ascii=False) + "\n오류:\n- " + "\n- ".join(errors)
        for page, errors in failed
    )
    return [*messages, ("human", f"{instruction}\n\n{report}")]


DREAMING_SYSTEM = (
    """너는 기존 위키를 새 원문으로 갱신하는 편집자다. 아래 규칙을 지켜 답한다.
- 새 원문이 위키 주제와 관계없으면 relevant=false, updates와 new_pages는 빈 목록으로 답한다.
- updates: 반드시 `## 후보 문서:` 섹션에 나온 slug만 대상으로 ops를 낸다.
  후보 문서가 없으면 updates는 빈 목록이다. `## 기존 위키 문서` 목록은 [[slug|제목]] 링크 작성과
  new_pages 중복 방지용이며 updates 대상으로 쓰지 않는다.
  기존 문장을 바꿔 말하기만 하는 수정은 하지 않는다.
  - add: 기존 내용과 모순되지 않는 새 사실·예시. section_title에 넣을 소제목을 쓴다.
  - replace: 원문과 충돌하는 기존 문장. 후보 문서에 표시된 sentence_id(s{n})와 text를 쓴다.
  - delete: 원문에 비춰 틀렸거나 낡은 기존 문장. 해당 후보 문서에 표시된 sentence_id(s{n})를 쓴다.
- text는 줄바꿈과 [^n] 마커가 없는 한 문장이며 `]`나 `\\`로 끝나지 않게 마침표 등으로 마무리한다.
  add·replace는 citations가 1개 이상 필요하다.
- source_chunk_id는 아래 `[chunk c1]`, `[chunk c2]`, ...의 짧은 id(예: `c1`) 중 하나만 쓴다.
  quote_text는 그 청크 본문에서 10자 이상을 글자 그대로 복사한다(청크가 10자 미만이면 청크 전체).
- new_pages: 어떤 기존 문서에도 맞지 않는 새 개념만 만든다.
  slug는 영문 소문자·숫자를 하이픈으로 이은 문자열이다(예: hybrid-search).
  body_md는 아래 문법을 따른다.
"""
    + BODY_GRAMMAR
    + SUPPLEMENT
)


def _format_dreaming_candidate(page, version, matched: list[str] | None, max_chars: int) -> str:
    """후보 문서를 중복 없이 섹션·문장 목록 단일 표현으로 만든다.

    문서가 `max_chars`를 넘으면 전체 소제목 목차와 매칭된 섹션(없으면 앞쪽 섹션)만 넣어
    방대한 문서에서도 Dreaming 입력 토큰이 폭증하지 않게 한다.
    """
    sections = split_sections(version.body_md)
    if not sections:
        lines = "\n".join(f"{s['sentence_id']}: {s['text']}" for s in version.sentences_json)
        return f"## 후보 문서: {page.slug} | {page.title}\n{lines}"

    titles = [title for title, _ in sections if title]
    header = f"## 후보 문서: {page.slug} | {page.title}"
    if titles:
        header += "\n목차: " + ", ".join(titles)

    rendered = []
    for title, items in sections:
        block = f"### {title}\n" if title else ""
        block += "\n".join(f"{sid}: {text}" for sid, text in items)
        rendered.append((title, block.strip()))

    if len(version.body_md) <= max_chars:
        body = "\n\n".join(block for _, block in rendered if block)
        return f"{header}\n{body}"

    wanted = {" ".join(t.split()).lower() for t in (matched or []) if t}
    picked: list[str] = []
    used = 0
    # 1순위: search_wiki가 매칭한 소제목 구간
    for title, block in rendered:
        norm = " ".join((title or "").split()).lower()
        if wanted and norm in wanted and block:
            picked.append(block)
            used += len(block)
    # 매칭 소제목이 없거나 아직 여유가 있으면 앞쪽 섹션으로 보충
    if not picked:
        for _, block in rendered:
            if not block:
                continue
            if picked and used + len(block) > max_chars:
                break
            picked.append(block)
            used += len(block)
    omitted = len(rendered) - len(picked)
    if omitted > 0:
        picked.append(f"(그 외 {omitted}개 섹션은 길이 제한으로 생략됨)")
    return f"{header}\n" + "\n\n".join(picked)


def build_dreaming_messages(
    rules: dict,
    document,
    chunks,
    candidates,
    pages,
    matched_sections: dict[str, list[str]] | None = None,
    max_candidate_chars: int = 2000,
    id_to_alias: dict[str, str] | None = None,
):
    """`candidates`는 (WikiPage, 현재 WikiVersion) 목록, `pages`는 전체 WikiPage 목록이다."""
    if id_to_alias is None:
        id_to_alias, _ = chunk_aliases(chunks)
    parts = [
        "## 새 문서용 스키마 규칙\n" + json.dumps(rules, ensure_ascii=False),
        "## 기존 위키 문서 (slug | 제목)\n"
        + ("\n".join(f"{p.slug} | {p.title}" for p in pages) or "(없음)"),
    ]
    matched_sections = matched_sections or {}
    for page, version in candidates:
        parts.append(
            _format_dreaming_candidate(
                page, version, matched_sections.get(str(page.pk)), max_candidate_chars
            )
        )
    chunk_lines = "\n".join(f"[chunk {id_to_alias[str(c.id)]}]\n{c.body_text}" for c in chunks)
    parts.append(f"## 새 원문: {document.title}\n{chunk_lines}")
    return [("system", DREAMING_SYSTEM), ("human", "\n\n".join(parts))]


COMPACT_SYSTEM = (
    """너는 패치가 누적된 위키 문서 하나를 연결된 원문 청크로 다시 정리하는 편집자다.
아래 규칙을 지켜 pages 목록에 대상 문서 1개만 담아 답한다.
- 대상 문서의 slug는 기존 slug를 그대로 유지한다.
- title은 기존 제목을 유지한다. 재구성한 본문의 중심 주제가 기존 제목보다 넓어졌거나 다른 주제로
  바뀐 경우에만 그 주제를 나타내는 새 제목으로 바꾼다.
"""
    + SCHEMA_STYLE
    + """- 중복·파편화된 문장을 논리적으로 통합·재구성한다.
- 기존 위키 본문의 핵심 논점과 편집 내용은 연결된 원문 청크에서 근거를 찾을 수 있는
  범위 안에서 최대한 보존한다.
- "사용자가 직접 고친 문장"이 있으면 각 text를 한 글자도 바꾸지 않고 본문의 한 문장으로 남기고,
  함께 준 source_chunk_id·quote_text를 그 문장의 citations에 그대로 넣는다.
- 재구성 대상 문서에서 출처 마커 [^n]로 끝나지 않는 줄은 사용자가 적은 메모다. 본문에 옮기지 않는다
  (시스템이 원래 소제목 아래에 다시 붙인다).
"""
    + BODY_GRAMMAR
    + """\
- source_chunk_id는 아래 `[chunk c1]`, `[chunk c2]`, ...의 짧은 id(예: `c1`) 중 하나만 쓴다.
  quote_text는 그 청크 본문에서 10자 이상을 글자 그대로 복사한다(청크가 10자 미만이면 청크 전체).
  원문에 없는 내용은 쓰지 않는다.
- 다른 위키 문서를 언급하면 [[slug|표시제목]]으로 링크한다.
- category는 스키마 categories의 name 중 하나이거나 null이다.
- supplement_md는 빈 문자열("")로 둔다(다듬기는 보충을 새로 쓰지 않는다)."""
)

COMPACT_REPAIR = (
    "아래 문서 다듬기(Compaction) 결과가 출처 또는 형식 검증에 실패했다. "
    "오류를 고쳐 같은 slug의 문서 1개만 다시 출력하라."
)


def build_compaction_messages(
    rules: dict,
    page,
    current,
    sources,
    pages,
    protected=(),
    id_to_alias: dict[str, str] | None = None,
):
    """문서 다듬기(Compaction)용 프롬프트: 현재 위키 본문과 연결된 원문 청크만 전달한다.

    `protected`는 글자 그대로 남겨야 하는 사용자 수정 문장(`{"text", "citations"}`) 목록이다.
    """
    if id_to_alias is None:
        id_to_alias, _ = chunk_aliases([c for _, chunks in sources for c in chunks])
    parts = [
        "## 스키마 규칙\n" + json.dumps({**RULE_DEFAULTS, **rules}, ensure_ascii=False),
        "## 기존 위키 문서 (slug | 제목)\n"
        + ("\n".join(f"{p.slug} | {p.title}" for p in pages) or "(없음)"),
        f"## 재구성 대상 문서: {page.slug} | {page.title} (현재 버전 {current.version_no})\n"
        f"{current.body_md}",
    ]
    if protected:

        def _aliased(item):
            return {
                **item,
                "citations": [
                    {
                        **c,
                        "source_chunk_id": id_to_alias.get(
                            str(c["source_chunk_id"]), c["source_chunk_id"]
                        ),
                    }
                    for c in item.get("citations", [])
                ],
            }

        parts.append(
            "## 사용자가 직접 고친 문장\n"
            + "\n".join(json.dumps(_aliased(p), ensure_ascii=False) for p in protected)
        )
    for document, chunks in sources:
        chunk_lines = "\n".join(f"[chunk {id_to_alias[str(c.id)]}]\n{c.body_text}" for c in chunks)
        parts.append(f"## 연결된 원문: {document.title}\n{chunk_lines}")
    return [("system", COMPACT_SYSTEM), ("human", "\n\n".join(parts))]
