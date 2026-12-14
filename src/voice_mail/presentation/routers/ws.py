from dataclasses import asdict
from typing import Annotated
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from voice_mail.application.service import VoiceMailApplicationService
from voice_mail.domain.audio import MAX_AUDIO_BYTES
from voice_mail.domain.errors import VoiceMailError
from voice_mail.domain.mail import DomainError
from voice_mail.presentation.dependencies import provide_voice_mail_service
from voice_mail.presentation.routers.v1.router import to_response

router = APIRouter(tags=["Voice Mail Stream"])
Service = Annotated[VoiceMailApplicationService, Depends(provide_voice_mail_service)]


@router.websocket("/ws/voice-mail/{thread_id}")
async def voice_mail_stream(websocket: WebSocket, thread_id: str, service: Service):
    """클라이언트가 WAV 바이트를 한 번 보내면, 노드가 끝날 때마다 진행 상황을 JSON으로 보낸다.

    보내는 메시지: {"type": "progress", node, status, quality_score, iteration_count}
                 → 마지막에 {"type": "done", "result": {...}} 또는 {"type": "error", code, message}
    """
    await websocket.accept()
    try:
        audio = await websocket.receive_bytes()
        async for event in service.process_stream(thread_id, audio[: MAX_AUDIO_BYTES + 1]):
            await websocket.send_json({"type": "progress", **asdict(event)})
        result = await service.result(thread_id)
        await websocket.send_json({"type": "done", "result": to_response(websocket, result).model_dump()})
    except WebSocketDisconnect:
        # 클라이언트가 먼저 끊었다. 그래프도 여기서 멈추고, 마지막 체크포인트까지는 이력에 남는다.
        return
    except VoiceMailError as exc:
        await websocket.send_json({"type": "error", "code": exc.code, "message": str(exc)})
    except DomainError as exc:
        await websocket.send_json({"type": "error", "code": "INVALID_MAIL_CONTENT", "message": str(exc)})
    await websocket.close()
