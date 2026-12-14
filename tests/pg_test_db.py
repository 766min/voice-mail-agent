"""테스트 전용 PostgreSQL DB. 앱이 쓰는 voice_mail DB는 건드리지 않는다."""
import os
import psycopg
from psycopg import sql
from common.config import get_settings

TEST_DB_NAME = "voice_mail_test"


def _base(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://").rsplit("/", 1)[0]


def pg_test_url() -> str:
    url = os.getenv("TEST_DATABASE_URL") or f"{_base(get_settings().database_url)}/{TEST_DB_NAME}"
    # 실수로 앱 DB를 가리키면 테스트가 데이터를 지우므로 바로 멈춘다.
    if url.replace("postgresql+psycopg://", "postgresql://") == get_settings().database_url.replace("postgresql+psycopg://", "postgresql://"):
        raise RuntimeError("TEST_DATABASE_URL이 앱 DATABASE_URL과 같습니다. 테스트 전용 DB를 쓰세요.")
    return url


async def ensure_test_database(url: str) -> None:
    """같은 서버의 기본 DB(postgres)에 접속해 테스트 DB가 없으면 만든다."""
    name = url.rsplit("/", 1)[1]
    # CREATE DATABASE는 트랜잭션 안에서 실행할 수 없어 autocommit으로 연결한다.
    async with await psycopg.AsyncConnection.connect(f"{_base(url)}/postgres", autocommit=True) as conn:
        found = await (await conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))).fetchone()
        if not found:
            await conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
