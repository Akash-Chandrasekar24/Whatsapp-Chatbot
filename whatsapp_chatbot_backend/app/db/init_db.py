import asyncio
import logging

from sqlalchemy import text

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
    "email": "chandrup0718@outlook.com",
    "phone_number": "919042428639",
    "is_active": True,
}


async def create_tables() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        # Read-only list for other tools (the lead flow): who each employee is and whether they connected Microsoft.
        await connection.execute(
            text(
                "CREATE OR REPLACE VIEW employee_directory AS "
                "SELECT e.employee_id, e.first_name, e.last_name, e.email, e.phone_number, e.is_active, "
                "EXISTS (SELECT 1 FROM oauth_tokens t WHERE t.employee_id = e.employee_id) AS microsoft_connected "
                "FROM employees e"
            )
        )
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
