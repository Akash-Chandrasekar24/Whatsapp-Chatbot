import asyncio
import logging

from app.core.config import settings
from app.core.logging import setup_logging
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models import Employee

logger = logging.getLogger(__name__)

DEFAULT_EMPLOYEE = {
    "employee_id": 210292,
    "first_name": "Chandru",
    "last_name": "Pugalendhi",
    "email": "akashchandrasekar24_gmail.com#ext#@akashchandrasekar24gmail.onmicrosoft.com",
    "phone_number": "919042428639",
    "is_active": True,
}


async def create_tables() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    logger.info("Tables ready: %s", ", ".join(sorted(Base.metadata.tables)))


async def seed_default_employee() -> None:
    async with SessionLocal() as session:
        employee_id = DEFAULT_EMPLOYEE["employee_id"]
        if await session.get(Employee, employee_id) is not None:
            logger.info("Employee %s already exists, skipping insert", employee_id)
            return
        session.add(Employee(**DEFAULT_EMPLOYEE))
        await session.commit()
        logger.info("Inserted employee %s", employee_id)


async def main() -> None:
    """Create missing tables and the default employee. Run: uv run python -m app.db.init_db"""
    setup_logging(settings.log_level)
    try:
        await create_tables()
        await seed_default_employee()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
