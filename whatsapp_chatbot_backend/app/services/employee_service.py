import re
from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Employee

MAX_MATCHES = 8


@dataclass(frozen=True)
class Colleague:
    name: str  # "First Last"
    email: str


async def get_employee_by_phone(db: AsyncSession, phone_number: str) -> Employee | None:
    result = await db.execute(select(Employee).where(Employee.phone_number == phone_number))
    return result.scalar_one_or_none()


def _like(word: str) -> str:
    """A prefix pattern with the LIKE wildcards in the word made harmless."""
    return re.sub(r"([\\%_])", r"\\\1", word) + "%"


async def find_colleagues(db: AsyncSession, query: str) -> list[Colleague]:
    """Active employees whose first or last name starts with every word of the query ("chandru", "chandru p").

    Returns at most MAX_MATCHES + 1, so the caller can tell that there are more.
    """
    words = [w for w in re.split(r"\s+", query.strip().lower()) if w][:3]
    if not words:
        return []
    statement = select(Employee.first_name, Employee.last_name, Employee.email).where(Employee.is_active.is_(True))
    for word in words:
        pattern = _like(word)
        statement = statement.where(
            or_(
                func.lower(Employee.first_name).like(pattern, escape="\\"),
                func.lower(Employee.last_name).like(pattern, escape="\\"),
            )
        )
    rows = await db.execute(statement.order_by(Employee.first_name, Employee.last_name).limit(MAX_MATCHES + 1))
    return [Colleague(f"{first} {last}".strip(), email) for first, last, email in rows]


async def names_by_email(db: AsyncSession, emails: list[str]) -> dict[str, str]:
    """{email: "First Last"} for the active employees among these addresses (lowercase)."""
    if not emails:
        return {}
    rows = await db.execute(
        select(Employee.email, Employee.first_name, Employee.last_name).where(
            Employee.is_active.is_(True), Employee.email.in_([e.lower() for e in emails])
        )
    )
    return {email: f"{first} {last}".strip() for email, first, last in rows}
