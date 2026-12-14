from enum import StrEnum

class MailStatus(StrEnum):
    SENT = "SENT"                    # 모의 발송 완료
    NEEDS_CONTACT = "NEEDS_CONTACT"  # 수신자 이메일을 확정하지 못해 발송하지 않음
    PENDING_APPROVAL = "PENDING_APPROVAL"  # 발송 직전, 사람 승인을 기다리는 중
    REJECTED = "REJECTED"            # 승인자가 반려해 발송하지 않음
    NEEDS_CHOICE = "NEEDS_CHOICE"    # 같은 이름이 여러 명이라 사람이 고르기를 기다리는 중

class ContactAction(StrEnum):
    MATCHED = "MATCHED"        # 주소록에 있던 연락처를 그대로 사용
    CREATED = "CREATED"        # 음성에 나온 이메일로 새로 등록
    UPDATED = "UPDATED"        # 음성에 나온 이메일로 기존 연락처 갱신
    UNRESOLVED = "UNRESOLVED"  # 이메일을 알 수 없음
    AMBIGUOUS = "AMBIGUOUS"    # 같은 이름이 여러 명이라 누구인지 모름 (11단계)

class ApprovalAction(StrEnum):
    APPROVE = "approve"   # 초안 그대로 발송
    EDIT = "edit"         # 고친 제목·본문(·주소)으로 발송
    REJECT = "reject"     # 발송하지 않음
