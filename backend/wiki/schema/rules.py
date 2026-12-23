"""`WikiSchema.rules_json` 구조 검증 (docs/SPEC.md §4.1)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Category(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""


class RulesJson(BaseModel):
    # 시드 호환을 위해 더 이상 쓰지 않는 과거 키(relation_types 등)는 무시한다
    model_config = ConfigDict(extra="ignore")

    classification_criteria: str
    categories: list[Category] = []
    sections: list[str] = Field(min_length=1)
    preserve_questions: bool = False
    # 아래 세 키가 없는 과거 행도 기본값으로 통과한다(마이그레이션 없음)
    summary_depth: Literal["concise", "balanced", "detailed", "enriched"] = "balanced"
    section_mode: Literal["fixed", "auto_keywords"] = "fixed"
    focus_keywords: list[str] = Field(default=[], max_length=20)

    @field_validator("focus_keywords", mode="before")
    @classmethod
    def _clean_keywords(cls, value):
        # 문자열이 아닌 항목이 섞이면 그대로 넘겨 pydantic이 400 타입 오류를 내게 한다
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            return value
        return list(dict.fromkeys(v.strip() for v in value if v.strip()))

    @field_validator("categories")
    @classmethod
    def _unique_category_names(cls, value):
        names = [c.name for c in value]
        if len(names) != len(set(names)):
            raise ValueError("categories의 name이 겹칩니다.")
        return value


class RecommendedTree(BaseModel):
    paths: list[list[str]] = Field(min_length=1)
