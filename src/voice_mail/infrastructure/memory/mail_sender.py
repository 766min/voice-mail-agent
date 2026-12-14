from common.logger import get_logger

logger = get_logger(__file__)

class LoggingMailSender:
    """실제로 보내지 않고 로그만 남기는 발송기 (7단계에서 MCP 도구로 바꾼다)"""

    async def send(self, thread_id: str, to: str, subject: str, body: str) -> str:
        logger.info("[모의 발송] thread=%s to=%s subject=%s", thread_id, to, subject)
        return f"simulated_sent:{thread_id}"
