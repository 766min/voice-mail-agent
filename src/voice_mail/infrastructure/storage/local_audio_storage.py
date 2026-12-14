import asyncio
from pathlib import Path


class LocalAudioStorage:
    """AudioStorage 포트의 구현. 업로드 폴더에 <thread_id>.wav로 저장한다."""

    def __init__(self, upload_dir: str):
        self._dir = Path(upload_dir)

    async def save(self, thread_id: str, data: bytes) -> str:
        path = self._dir / f"{thread_id}.wav"
        # 파일 쓰기는 동기 I/O라 스레드로 넘긴다.
        await asyncio.to_thread(self._dir.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(path.write_bytes, data)
        return str(path)
