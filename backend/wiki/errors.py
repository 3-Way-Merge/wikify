"""wiki 도메인 에러 (docs/CONVENTIONS.md §3).

Job 실패 사유에는 `<CODE>: <default_detail>`로 남는다 (docs/SPEC.md §5).
"""

from config.exceptions import ApiError


class CitationVerificationFailed(ApiError):
    status_code = 422
    default_code = "citation_verification_failed"
    default_detail = "인용문이 원문 구간과 일치하지 않아 위키 반영을 중단했습니다."


class LlmOutputInvalid(ApiError):
    status_code = 502
    default_code = "llm_output_invalid"
    default_detail = "LLM 응답을 해석하지 못했습니다."


class VersionConflict(ApiError):
    status_code = 409
    default_code = "version_conflict"
    default_detail = "기준 버전이 최신이 아닙니다. 새로고침 후 다시 시도하세요."


class ProposalNotPending(ApiError):
    status_code = 409
    default_code = "proposal_not_pending"
    default_detail = "이미 처리된 제안입니다."


class LlmKeyInvalid(ApiError):
    """등록한 키나 모델을 공급자가 받지 않거나, 키를 복호화할 수 없음 (docs/SPEC.md §5)."""

    status_code = 400
    default_code = "llm_key_invalid"
    default_detail = "LLM 키나 모델 설정이 올바르지 않습니다. 설정에서 다시 등록하세요."


class WikiJobInProgress(ApiError):
    """위키 작업이 원문 청크·문서를 쓰고 있어 고아 문서를 완전 삭제할 수 없음 (SPEC §4.2-6)."""

    status_code = 409
    default_code = "job_in_progress"
    default_detail = (
        "위키 작업이 진행 중이라 문서를 삭제할 수 없습니다. 작업이 끝난 뒤 다시 시도하세요."
    )


class CompactionNotReady(ApiError):
    """연결된 원문 청크가 없어 문서 다듬기(Compaction)를 시작할 수 없음 (docs/SPEC.md §7.2)."""

    status_code = 400
    default_code = "invalid"
    default_detail = "재구성에 사용할 연결된 원문 청크가 없습니다."
