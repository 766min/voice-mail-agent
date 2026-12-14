import asyncio
import sys
from common.config import get_settings
from common.database import DatabaseManager
from common.logger import setup_logging

db_manager = DatabaseManager(get_settings())

async def main() -> None:
    await db_manager.initialize()
    async with db_manager.pool.connection() as conn:
        cur = await conn.execute("SELECT tablename FROM pg_tables WHERE tablename LIKE 'checkpoint%' ORDER BY 1")
        print([row[0] for row in await cur.fetchall()])
    await db_manager.close()

if __name__ == "__main__":
    setup_logging(get_settings().logging_mode)
    # 윈도우의 기본 이벤트 루프(Proactor)로는 psycopg 비동기 연결을 열 수 없다.
    # 그래서 윈도우에서만 Selector 루프를 쓰게 지정한다. 맥·리눅스는 기본값(None) 그대로 된다.
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(main(), loop_factory=loop_factory)
