from common.database import DatabaseManager
from voice_mail.domain.mail import Contact, EmailAddress

# 이름은 같은 사람이 여럿일 수 있어 UNIQUE를 걸지 않는다. 이메일은 한 사람에게만 속한다.
CREATE_CONTACTS = """
CREATE TABLE IF NOT EXISTS contacts (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""
CREATE_NAME_INDEX = "CREATE INDEX IF NOT EXISTS contacts_name_idx ON contacts (name)"


class PgContactRepository:
    """ContactRepository 포트의 PostgreSQL 구현. 커넥션은 공통 풀에서 빌려 쓴다."""

    def __init__(self, db: DatabaseManager):
        self._db = db

    async def setup(self) -> None:
        async with self._db.pool.connection() as conn:
            await conn.execute(CREATE_CONTACTS)
            await conn.execute(CREATE_NAME_INDEX)

    async def find_by_name(self, name: str) -> list[Contact]:
        async with self._db.pool.connection() as conn:
            cur = await conn.execute("SELECT name, email FROM contacts WHERE name = %s ORDER BY id", (name,))
            rows = await cur.fetchall()
        return [Contact(row[0], EmailAddress(row[1])) for row in rows]

    async def add(self, contact: Contact) -> None:
        # shortcut: 같은 이메일이 다른 이름으로 이미 있으면 덮어쓰지 않고 넘어간다. 실제 서비스라면 사람에게 확인한다.
        async with self._db.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO contacts (name, email) VALUES (%s, %s) ON CONFLICT (email) DO NOTHING",
                (contact.name, contact.email.value),
            )

    async def change_email(self, name: str, email: EmailAddress) -> None:
        async with self._db.pool.connection() as conn:
            await conn.execute("UPDATE contacts SET email = %s WHERE name = %s", (email.value, name))
