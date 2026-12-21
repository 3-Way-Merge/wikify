"""collector 앱 도메인 예외 (config.exceptions.ApiError 서브클래스)."""

from config.exceptions import ApiError


class DuplicateSourceError(ApiError):
    status_code = 409
    default_code = "duplicate_source"
    default_detail = "이미 동일한 내용의 원문이 수집되어 있습니다."


class SourceArchivedError(ApiError):
    """사용자가 삭제해 숨긴 원문 (docs/SPEC.md §4.4). 복원은 지원하지 않는다."""

    status_code = 409
    default_code = "source_archived"
    default_detail = "삭제한 원문은 다시 수집할 수 없습니다."


class SourceDeleteBlockedError(ApiError):
    """위키 작업이 원문 청크를 읽고 있을 수 있어 원문을 삭제할 수 없음 (docs/SPEC.md §4.4)."""

    status_code = 409
    default_code = "job_in_progress"
    default_detail = (
        "위키 작업이 진행 중이라 원문을 삭제할 수 없습니다. 작업이 끝난 뒤 다시 시도하세요."
    )


class NotionAuthError(ApiError):
    status_code = 400
    default_code = "notion_auth_error"
    default_detail = "Notion 인증에 실패했습니다. Integration 토큰을 확인하고 다시 입력하세요."


class NotionPageAccessError(NotionAuthError):
    default_detail = (
        "Notion 페이지 URL과 접근 권한을 확인하세요. "
        "페이지의 '⋯ → 연결'에서 Integration을 추가할 수 있습니다."
    )


class NotionUpstreamError(ApiError):
    status_code = 502
    default_code = "notion_upstream_error"
    default_detail = "Notion API 응답 처리 중 일시적인 오류가 발생했습니다."


class InvalidSourceInputError(ApiError):
    status_code = 400
    default_code = "invalid_source_input"
    default_detail = "입력한 원문을 처리할 수 없습니다."


class SourceFetchError(ApiError):
    status_code = 502
    default_code = "source_fetch_error"
    default_detail = "외부 원문을 가져오는 중 오류가 발생했습니다."


class DuplicateTopicError(ApiError):
    status_code = 409
    default_code = "duplicate_topic"
    default_detail = "같은 키워드와 채널의 관심 토픽이 이미 등록되어 있습니다."
