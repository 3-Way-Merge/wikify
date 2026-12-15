"""Proposal candidate_json 판별 공용 스키마 (Pydantic v2 discriminated union)."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter


class ProposalCitation(BaseModel):
    source_chunk_id: str
    quote_text: str


class SentencePatchCandidate(BaseModel):
    op: Literal["add", "replace", "delete"]
    before_text: str = ""
    after_text: str = ""
    citations: list[ProposalCitation]
    sentence_id: str | None = None
    section_title: str | None = None
    change_summary: str = ""
    source_version_id: str | None = None


class CompactionCandidate(BaseModel):
    op: Literal["compact"] = "compact"
    before_body_md: str
    after_body_md: str
    sentences: list[dict]
    citations: list[dict]
    metadata: dict = Field(default_factory=dict)
    schema_id: str
    change_summary: str = ""
    versions_since_compaction: int = 0


ProposalCandidate = Annotated[
    SentencePatchCandidate | CompactionCandidate, Field(discriminator="op")
]
_ADAPTER = TypeAdapter(ProposalCandidate)


def parse_candidate(raw: dict) -> SentencePatchCandidate | CompactionCandidate:
    """`Proposal.candidate_json`을 op 필드로 판별해 타입이 보장된 모델로 돌려준다."""
    data = raw if "op" in raw else {**raw, "op": "replace"}
    return _ADAPTER.validate_python(data)
