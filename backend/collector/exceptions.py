"""collector 앱 도메인 예외 (config.exceptions.ApiError 서브클래스)."""

from config.exceptions import ApiError


class DuplicateSourceError(ApiError):
    status_code = 409
    default_code = "duplicate_source"
    default_detail = "이미 동일한 내용의 원문이 수집되어 있습니다."


class NotionAuthError(ApiError):
    status_code = 400
    default_code = "notion_auth_error"
    default_detail = "Notion 토큰 인증에 실패했거나 페이지 접근 권한이 없습니다."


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
