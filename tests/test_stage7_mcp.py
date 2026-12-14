import pytest
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from voice_mail.domain.errors import MailSendFailed
from voice_mail.infrastructure.mcp.mail_sender import McpMailSender


def fake_mail_server(fail: bool = False) -> FastMCP:
    """mcp-server와 같은 이름·인자의 send_email 도구만 가진 시험용 서버"""
    mcp = FastMCP("FakeMailServer")
    sent: list[dict] = []

    @mcp.tool()
    async def send_email(thread_id: str, to: str, subject: str, body: str) -> dict:
        if fail:
            raise ToolError("발송 기록 실패")
        sent.append({"thread_id": thread_id, "to": to})
        return {"status": "simulated_sent", "message_id": f"simulated_sent:{thread_id}"}

    mcp.sent = sent
    return mcp


async def test_sender_calls_send_email_tool():
    server = fake_mail_server()
    sender = McpMailSender(server)

    result = await sender.send("t-mcp-1", "minji@example.com", "제목", "본문")

    assert result == "simulated_sent:t-mcp-1"
    assert server.sent == [{"thread_id": "t-mcp-1", "to": "minji@example.com"}]


async def test_tool_error_becomes_mail_send_failed():
    sender = McpMailSender(fake_mail_server(fail=True))

    with pytest.raises(MailSendFailed, match="발송 기록 실패"):
        await sender.send("t-mcp-2", "minji@example.com", "제목", "본문")


async def test_unreachable_server_becomes_mail_send_failed():
    sender = McpMailSender("http://127.0.0.1:9/mcp")   # 아무도 듣지 않는 포트

    with pytest.raises(MailSendFailed):
        await sender.send("t-mcp-3", "minji@example.com", "제목", "본문")
