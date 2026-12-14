from voice_mail.domain.mail import Contact, EmailAddress

class InMemoryContactRepository:
    """프로세스 메모리에 두는 주소록 (4단계에서 PostgreSQL 구현으로 바꾼다)"""

    def __init__(self, contacts: list[Contact] | None = None):
        self._contacts: list[Contact] = list(contacts or [])

    async def find_by_name(self, name: str) -> list[Contact]:
        return [c for c in self._contacts if c.name == name]

    async def add(self, contact: Contact) -> None:
        self._contacts.append(contact)

    async def change_email(self, name: str, email: EmailAddress) -> None:
        self._contacts = [Contact(c.name, email) if c.name == name else c for c in self._contacts]
