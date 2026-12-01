from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Employee


async def get_employee_by_phone(db: AsyncSession, phone_number: str) -> Employee | None:
    result = await db.execute(select(Employee).where(Employee.phone_number == phone_number))
    return result.scalar_one_or_none()
