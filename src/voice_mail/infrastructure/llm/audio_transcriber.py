import asyncio
import base64
from pathlib import Path
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from voice_mail.domain.errors import ModelUnavailable
from voice_mail.infrastructure.llm.prompts import TRANSCRIBE_PROMPT


class LlmAudioTranscriber:
    """AudioTranscriber 포트의 구현. 어떤 채팅 모델을 쓸지는 밖에서 주입받는다."""

    def __init__(self, llm: BaseChatModel):
        self._llm = llm

    async def transcribe(self, audio_path: str) -> str:
        # 파일 읽기는 이벤트 루프를 멈추는 동기 I/O라 스레드로 넘긴다.
        raw = await asyncio.to_thread(Path(audio_path).read_bytes)
        audio = base64.b64encode(raw).decode()
        # LangChain 표준 오디오 블록. 공급자 패키지가 각자의 형식(Gemini inline_data 등)으로 바꿔 보낸다.
        message = HumanMessage(content=[
            {"type": "text", "text": TRANSCRIBE_PROMPT},
            {"type": "audio", "base64": audio, "mime_type": "audio/wav"},
        ])
        try:
            response = await self._llm.ainvoke([message])
        except Exception as exc:  # 공급자마다 예외 종류가 달라 포트의 약속(ModelUnavailable)으로 바꾼다
            raise ModelUnavailable(f"전사 모델 호출 실패: {exc!r}") from exc
        return response.text.strip()
