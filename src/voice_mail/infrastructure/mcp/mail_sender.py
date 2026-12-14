from fastmcp import Client, FastMCP
from voice_mail.domain.errors import MailSendFailed


class McpMailSender:
    """FastMCP 서버의 send_email 도구로 발송하는 어댑터.

    server는 보통 "http://127.0.0.1:8001/mcp" 같은 주소다.
    테스트에서는 FastMCP 객체를 바로 넘겨 네트워크 없이 연결한다.
    """

    def __init__(self, server: str | FastMCP):
        self._server = server

    async def send(self, thread_id: str, to: str, subject: str, body: str) -> str:
        try:
            # 요청마다 연결한다. shortcut: 발송이 잦아지면 lifespan에서 연결을 한 번 열어 재사용
            async with Client(self._server) as client:
                result = await client.call_tool(
                    "send_email",
                    {"thread_id": thread_id, "to": to, "subject": subject, "body": body},
                )
        except Exception as exc:  # 연결 실패, 도구 오류(ToolError), 시간 초과
            raise MailSendFailed(f"MCP 발송 도구 호출 실패: {exc}") from exc
        return result.data["message_id"]
