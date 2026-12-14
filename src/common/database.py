from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from common.config import Settings
from common.logger import get_logger

logger = get_logger(__name__)


class DatabaseManager:
    """PostgreSQL 연결 풀과 LangGraph 체크포인터를 관리한다."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._pool: AsyncConnectionPool | None = None

    @property
    def pool(self) -> AsyncConnectionPool:
        if self._pool is None:
            raise RuntimeError("DB 풀이 열리지 않았습니다. initialize()를 먼저 호출하세요.")
        return self._pool

    async def initialize(self) -> None:
        s = self._settings
        # autocommit=True : 체크포인터 마이그레이션의 CREATE INDEX CONCURRENTLY는 트랜잭션 안에서 실행할 수 없다.
        # check : 연결을 빌려주기 전에 살아 있는지 확인한다 (DB 재시작 뒤 끊긴 연결 방지)
        # psycopg는 postgresql:// 형식만 받는다. SQLAlchemy식 postgresql+psycopg:// 주소를 바꿔 준다.
        self._pool = AsyncConnectionPool(
            conninfo=s.database_url.replace("postgresql+psycopg://", "postgresql://"),
            min_size=s.db_pool_min_size,
            max_size=s.db_pool_max_size,
            timeout=s.db_pool_timeout_seconds,
            kwargs={"autocommit": True},
            check=AsyncConnectionPool.check_connection,
            open=False,
        )
        await self._pool.open(wait=True)
        async with self._pool.connection() as conn:
            await AsyncPostgresSaver(conn).setup()
        logger.info("[DB] 풀 열기와 체크포인트 테이블 준비 완료")

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
            logger.info("[DB] 풀 종료 완료")

    @staticmethod
    def get_checkpointer(conn: AsyncConnection) -> AsyncPostgresSaver:
        return AsyncPostgresSaver(conn)