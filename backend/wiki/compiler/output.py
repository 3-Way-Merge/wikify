"""LLM 컴파일 출력 JSON(위키 문서 하나)의 구조 검증 모델 (docs/SPEC.md §8.1)."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError, model_validator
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
    # 원문 밖 보충(summary_depth=enriched). 출처 검증 대상이 아니고 본문·색인에 섞지 않는다
    supplement_md: str = ""
    metadata: dict[str, Any] = {}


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
    # 기본값을 두면 strict 스키마의 required에서 빠지므로 없는 키는 아래 검증기가 채운다
    supplement_md: str

    @model_validator(mode="before")
    @classmethod
    def _default_supplement(cls, data):
        # 보충 키 하나가 빠졌다고 문서(Dreaming은 응답 전체)를 실패시키지 않는다
        if isinstance(data, dict) and data.get("supplement_md") is None:
            data = {**data, "supplement_md": ""}
        return data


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
