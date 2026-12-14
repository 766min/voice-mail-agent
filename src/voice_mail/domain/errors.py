"""유스케이스가 실패하는 이유. HTTP를 모르고 code 문자열만 갖는다. HTTP 상태로 바꾸는 일은 presentation이 한다."""


class VoiceMailError(Exception):
    code = "VOICE_MAIL_ERROR"


class InvalidThreadId(VoiceMailError):
    code = "INVALID_THREAD_ID"


class ThreadNotFound(VoiceMailError):
    code = "THREAD_NOT_FOUND"


class DuplicateThread(VoiceMailError):
    code = "DUPLICATE_THREAD"


class AudioTooLarge(VoiceMailError):
    code = "AUDIO_TOO_LARGE"


class UnsupportedAudio(VoiceMailError):
    code = "UNSUPPORTED_AUDIO"


class ModelUnavailable(VoiceMailError):
    """모델 호출 실패. LLM 어댑터가 공급자별 예외를 이것으로 바꿔 던진다."""
    code = "MODEL_UNAVAILABLE"


class MailSendFailed(VoiceMailError):
    """발송 실패. 발송 어댑터가 MCP 연결·도구 오류를 이것으로 바꿔 던진다."""
    code = "MAIL_SEND_FAILED"


class InvalidApprovalToken(VoiceMailError):
    code = "INVALID_APPROVAL_TOKEN"


class NotPendingApproval(VoiceMailError):
    code = "NOT_PENDING_APPROVAL"


class NotPendingChoice(VoiceMailError):
    code = "NOT_PENDING_CHOICE"


class InvalidContactChoice(VoiceMailError):
    code = "INVALID_CONTACT_CHOICE"
