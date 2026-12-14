from voice_mail.application.service import VoiceMailApplicationService


def provide_voice_mail_service() -> VoiceMailApplicationService:
    # 실제 객체는 wiring에서 dependency_overrides로 바꿔 끼운다(교안 실습1 패턴).
    raise NotImplementedError("VoiceMailApplicationService가 바인딩되지 않았습니다.")
