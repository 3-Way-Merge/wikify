"""`WikiSchema.rules_json` 구조 검증 (docs/SPEC.md §8.3)."""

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

    @field_validator("categories")
    @classmethod
    def _unique_category_names(cls, value):
        names = [c.name for c in value]
        if len(names) != len(set(names)):
            raise ValueError("categories의 name이 겹칩니다.")
        return value


class RecommendedTree(BaseModel):
    paths: list[list[str]] = Field(min_length=1, max_length=50)
