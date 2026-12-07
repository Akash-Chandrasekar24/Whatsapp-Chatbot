"""Admin dashboard: the page at /admin and its JSON API under /admin/api (all protected by the admin sign-in)."""

import logging
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import admin_auth
from app.core.admin_auth import require_admin
from app.core.config import settings
from app.core.rate_limit import RateLimiter
from app.db.session import get_db
from app.models import Employee
from app.services import admin_service, event_service, gateway_service

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parents[2] / "admin" / "static"
MAX_CSV_BYTES = 2_000_000

login_limiter = RateLimiter(10, 15 * 60)  # 10 sign-in attempts per 15 minutes per address

router = APIRouter(prefix="/admin", tags=["Admin"], include_in_schema=False)
protected = APIRouter(prefix="/api", dependencies=[Depends(require_admin)])
Db = Annotated[AsyncSession, Depends(get_db)]


@router.get("")
@router.get("/")
async def page() -> FileResponse:
    if settings.admin_password is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})


class Login(BaseModel):
    username: str
    password: str


@router.post("/api/login")
async def login(body: Login, request: Request, response: Response, db: Db) -> dict[str, str]:
    if settings.admin_password is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    address = request.client.host if request.client else "unknown"
    if not login_limiter.allow(address):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in a few minutes.")
    if not admin_auth.check_credentials(body.username, body.password):
        logger.warning("Admin sign-in failed from %s", address)
        await event_service.log_event(db, "admin_login", "failure", details={"from": address})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong username or password")
    response.set_cookie(
        admin_auth.COOKIE, admin_auth.new_session(), max_age=settings.admin_session_hours * 3600, httponly=True,
        samesite="strict", secure=settings.app_env == "production", path="/admin",
    )
    await event_service.log_event(db, "admin_login", details={"from": address})
    return {"user": settings.admin_username}


@router.post("/api/logout")
async def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(admin_auth.COOKIE, path="/admin")
    return {"ok": True}


@router.get("/api/me")
async def me(user: Annotated[str, Depends(require_admin)]) -> dict[str, Any]:
    return {"user": user, "environment": settings.app_env}


# ---------------------------------------------------------------- monitoring


@protected.get("/overview")
async def overview(db: Db) -> dict[str, Any]:
    return await admin_service.overview(db)


@protected.get("/health")
async def health(db: Db, hours: Annotated[int, Query(ge=1, le=720)] = 24) -> dict[str, Any]:
    return await admin_service.health(db, hours)


@protected.get("/incidents")
async def incidents(db: Db, days: Annotated[int, Query(ge=1, le=30)] = 7) -> list[dict[str, Any]]:
    return await admin_service.incidents(db, days)


@protected.get("/traffic")
async def traffic(db: Db, hours: Annotated[int, Query(ge=1, le=720)] = 24) -> dict[str, Any]:
    return await admin_service.traffic(db, hours)


@protected.get("/events")
async def events(
    db: Db,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    type_filter: Annotated[str | None, Query(alias="type")] = None,
) -> dict[str, Any]:
    return {
        "items": await admin_service.recent_events(db, limit, status_filter, type_filter),
        "types": await admin_service.event_types(db),
    }


@protected.get("/gateway")
async def gateway(db: Db, hours: Annotated[int, Query(ge=1, le=720)] = 24) -> dict[str, Any]:
    return await gateway_service.details(db, hours)


@protected.post("/gateway/check")
async def gateway_check(db: Db) -> dict[str, Any]:
    """Tests every model through the proxy with a tiny request (costs a few tokens), so it only runs on a click."""
    try:
        result = await gateway_service.check_models()
    except Exception as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"The LiteLLM proxy did not answer ({type(exc).__name__})") from None
    await event_service.log_event(db, "admin_gateway_check", details={"models": len(result), "failing": sum(not r["ok"] for r in result)})
    return {"models": result}


# ---------------------------------------------------------------- employees


class EmployeeIn(BaseModel):
    employee_id: int | str
    first_name: str
    last_name: str
    email: str
    phone_number: str | None = None
    is_active: bool = True


class EmployeeEdit(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    phone_number: str | None = None
    is_active: bool | None = None


def _invalid(exc: admin_service.Invalid) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))


@protected.get("/employees")
async def employees(
    db: Db,
    q: str = "",
    state: Annotated[str, Query(pattern="^(all|active|inactive)$")] = "all",
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> dict[str, Any]:
    return await admin_service.list_employees(db, q, state, page, size)


@protected.get("/employees/template.csv", response_class=PlainTextResponse)
async def template() -> Response:
    return Response(
        admin_service.TEMPLATE_CSV, media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="employees-template.csv"'},
    )


@protected.get("/employees/export.csv")
async def export(db: Db) -> Response:
    return Response(
        await admin_service.export_csv(db), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="employees.csv"'},
    )


@protected.post("/employees/import")
async def import_employees(
    request: Request,
    db: Db,
    dry_run: bool = True,
    existing: Annotated[str, Query(pattern="^(skip|update)$")] = "skip",
) -> dict[str, Any]:
    """The body is the CSV text itself (sent with Content-Type: text/csv)."""
    raw = await request.body()
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The file is larger than 2 MB")
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The file must be saved as UTF-8 text") from None
    try:
        result = await admin_service.import_csv(db, content, existing, dry_run)
    except admin_service.Invalid as exc:
        raise _invalid(exc) from None
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Another change conflicted with this import. Try again.") from None
    if not dry_run:
        await event_service.log_event(
            db, "admin_employees_imported", details={k: result[k] for k in ("created", "updated", "skipped_existing", "error_count")}
        )
    return result


@protected.post("/employees", status_code=status.HTTP_201_CREATED)
async def add_employee(body: EmployeeIn, db: Db) -> dict[str, Any]:
    try:
        row = admin_service.clean_employee(body.model_dump())
    except admin_service.Invalid as exc:
        raise _invalid(exc) from None
    try:
        db.add(Employee(**row))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "That employee ID, email or phone number is already in use") from None
    await event_service.log_event(db, "admin_employee_added", employee_id=row["employee_id"])
    return {"employee_id": row["employee_id"]}


@protected.patch("/employees/{employee_id}")
async def edit_employee(employee_id: int, body: EmployeeEdit, db: Db) -> dict[str, bool]:
    employee = await db.get(Employee, employee_id)
    if employee is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such employee")
    try:
        changes = admin_service.clean_employee(body.model_dump(exclude_unset=True), partial=True)
    except admin_service.Invalid as exc:
        raise _invalid(exc) from None
    for key, value in changes.items():
        setattr(employee, key, value)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "That email or phone number is already in use") from None
    await event_service.log_event(db, "admin_employee_updated", employee_id=employee_id, details={"fields": sorted(changes)})
    return {"ok": True}


@protected.delete("/employees/{employee_id}")
async def remove_employee(employee_id: int, db: Db) -> dict[str, bool]:
    """Deletes the employee and, by the database's cascade rules, their chat history, drafts and Microsoft tokens.
    Audit events stay (their employee link is cleared)."""
    employee = await db.get(Employee, employee_id)
    if employee is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such employee")
    await db.delete(employee)
    await db.commit()
    await event_service.log_event(db, "admin_employee_removed", details={"employee_id": employee_id})
    return {"ok": True}


router.include_router(protected)
