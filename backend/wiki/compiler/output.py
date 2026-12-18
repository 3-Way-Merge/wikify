"""LLM 컴파일 출력 JSON(위키 문서 하나)의 구조 검증 모델 (docs/SPEC.md §8.1)."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

SLUG_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"


class CompiledCitation(BaseModel):
    source_chunk_id: UUID
    quote_text: str


class CompiledSentence(BaseModel):
    sentence_id: str
    text: str
    citations: list[CompiledCitation] = Field(min_length=1)


class CompileOutput(BaseModel):
    title: str
    slug: str = Field(pattern=SLUG_PATTERN)
    change_summary: str
    body_md: str
    sentences: list[CompiledSentence]
    category: str | None = None
    aliases: list[str] = []
    metadata: dict[str, Any] = {}

    @field_validator("aliases")
    @classmethod
    def _clean_aliases(cls, aliases: list[str]) -> list[str]:
        """검증되지 않은 LLM 글이라 문서를 실패시키지 않고 걸러 낸다."""
        cleaned = []
        for alias in (a.strip() for a in aliases):
            if alias and len(alias) <= 40 and alias not in cleaned:
                cleaned.append(alias)
        return cleaned[:5]


# LLM에 넘기는 느슨한 스키마: 제약을 빼야 한 문서의 위반이 응답 전체를 실패시키지 않고,
# OpenAI strict 모드처럼 모든 키를 필수로 요구하는 공급자에서도 쓸 수 있다.
# 문서마다 CompileOutput.model_validate로 다시 검증한다.
class LlmCitation(BaseModel):
    source_chunk_id: str
    quote_text: str


class LlmSentence(BaseModel):
    sentence_id: str
    text: str
    citations: list[LlmCitation]


class LlmPage(BaseModel):
    title: str
    slug: str
    change_summary: str
    body_md: str
    sentences: list[LlmSentence]
    category: str | None
    aliases: list[str] = Field(
        description="이 문서를 가리키는 한영 약어·다른 표기 3~5개. 제목과 같은 말은 넣지 않는다."
    )


class LlmCompileResult(BaseModel):
    pages: list[LlmPage]
    # 구조가 틀린 문서 (원본, 오류 목록). LLM에 주는 스키마에는 나오지 않는다
    invalid_pages: SkipJsonSchema[list[tuple[Any, list[str]]]] = []

    @model_validator(mode="before")
    @classmethod
    def _split_invalid_pages(cls, data):
        """공급자가 스키마를 강제하지 않으면(Anthropic 도구 호출 등) 한 문서의 키 누락이 응답 전체를
        실패시키므로, 틀린 문서만 떼어 수리 대상으로 넘긴다."""
        if not isinstance(data, dict) or not isinstance(data.get("pages"), list):
            return data
        valid, invalid, seen = [], [], set()
        for raw in data["pages"]:
            slug = raw.get("slug") if isinstance(raw, dict) else getattr(raw, "slug", None)
            try:
                LlmPage.model_validate(raw)
                valid.append(raw)
            except ValidationError as exc:
                # 원래 순서는 여기서만 안다. 앞에 같은 slug가 있었던 오류 사본은 둘째이므로 버린다
                if slug not in seen:
                    errors = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
                    invalid.append((raw, errors))
            if isinstance(slug, str):
                seen.add(slug)
        return {**data, "pages": valid, "invalid_pages": invalid}


# Dreaming LLM 출력 (docs/SPEC.md §8.4). 컴파일과 같은 이유로 느슨하게 받고 코드로 검증한다.
class LlmDreamingOp(BaseModel):
    op: str
    sentence_id: str | None
    section_title: str | None
    text: str
    citations: list[LlmCitation]


class LlmDreamingUpdate(BaseModel):
    slug: str
    change_summary: str
    ops: list[LlmDreamingOp]


class LlmDreamingResult(BaseModel):
    relevant: bool
    updates: list[LlmDreamingUpdate]
    new_pages: list[LlmPage]
