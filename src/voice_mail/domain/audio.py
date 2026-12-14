import re
from voice_mail.domain.errors import AudioTooLarge, InvalidThreadId, UnsupportedAudio

MAX_AUDIO_BYTES = 5 * 1024 * 1024
# thread_id는 업로드 파일 이름에도 쓰이므로 경로 문자(/, \, ..)가 들어갈 수 없게 막는다.
THREAD_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")


def check_thread_id(thread_id: str) -> None:
    if not THREAD_ID_PATTERN.fullmatch(thread_id):
        raise InvalidThreadId("thread_id는 영문·숫자·_·- 로 1~64자여야 합니다.")


def check_wav(data: bytes) -> None:
    """WAV 파일은 'RIFF' 4바이트, 크기 4바이트, 'WAVE' 4바이트로 시작한다."""
    if len(data) > MAX_AUDIO_BYTES:
        raise AudioTooLarge("음성 파일은 5 MiB 이하여야 합니다.")
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise UnsupportedAudio("WAV 파일만 받습니다.")
