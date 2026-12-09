"""Everything the admin dashboard shows or changes: health, traffic, activity, and the employee list."""

import csv
import io
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import String, cast, exists, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Employee, MessageHistory, OAuthToken
from app.services import monitor_service

CHAT_TYPES = ("chat_completed", "chat_failed", "chat_blocked_input", "chat_blocked_output", "chat_rejected")
WEBHOOK_ROUTE = "POST /webhook/whatsapp"
LABELS = {  # shown in the dashboard
    "app": "Application",
    "database": "Neon database",
    "mcp_server": "MCP server",
    "llm_gateway": "LLM gateway (LiteLLM)",
    "decision_router": "Decision router (Jev)",
    "domo_ai": "Domo AI",
    "whatsapp_api": "WhatsApp Cloud API",
}


def _since(hours: float) -> datetime:
    return datetime.now(UTC) - timedelta(hours=hours)


def _num(value: Any, digits: int = 0) -> float | int | None:
    return None if value is None else round(float(value), digits) if digits else int(round(float(value)))


# ---------------------------------------------------------------- health


async def health(db: AsyncSession, hours: int) -> dict[str, Any]:
    """Latest status, availability and a bucketed timeline for every component."""
    now = datetime.now(UTC)
    interval = settings.monitor_interval_seconds
    latest = (
        await db.execute(
            text(
                "SELECT DISTINCT ON (component) component, ok, latency_ms, detail, created_at "
                "FROM health_checks WHERE created_at >= :since ORDER BY component, created_at DESC"
            ),
            {"since": now - timedelta(minutes=10)},
        )
    ).all()
    first_app = (await db.execute(text("SELECT min(created_at) FROM health_checks WHERE component = 'app'"))).scalar()

    windows = {"24h": 24, "7d": 168, "30d": 720}
    availability: dict[str, dict[str, float | None]] = {}
    for label, h in windows.items():
        rows = (
            await db.execute(
                text(
                    "SELECT component, count(*) AS n, count(*) FILTER (WHERE ok) AS up, "
                    "avg(latency_ms) FILTER (WHERE ok) AS avg_ms FROM health_checks "
                    "WHERE created_at >= :since GROUP BY component"
                ),
                {"since": _since(h)},
            )
        ).all()
        for component, n, up, avg_ms in rows:
            if component == "app":  # a missing sample is downtime: the app was not running to take it
                covered = min(h * 3600, (now - first_app).total_seconds()) if first_app else 0
                expected = max(covered / interval, 1)
                value = min(up / expected, 1.0)
            else:
                value = up / n if n else None
            entry = availability.setdefault(component, {})
            entry[label] = None if value is None else round(value * 100, 2)
            entry[f"avg_ms_{label}"] = _num(avg_ms)

    bucket = max(300, hours * 3600 // 48)
    start = int((now - timedelta(hours=hours)).timestamp() // bucket * bucket)
    count = int(now.timestamp() // bucket * bucket - start) // bucket + 1
    cells = {
        (c, int(b)): (n, up)
        for c, b, n, up in (
            await db.execute(
                text(
                    "SELECT component, floor(extract(epoch FROM created_at) / :b) * :b AS bucket, count(*), "
                    "count(*) FILTER (WHERE ok) FROM health_checks WHERE created_at >= to_timestamp(:start) "
                    "GROUP BY 1, 2"
                ),
                {"b": bucket, "start": start},
            )
        ).all()
    }
    names = sorted({c for c, _ in cells} | {c for c, *_ in latest}, key=lambda c: list(LABELS).index(c) if c in LABELS else 99)
    latest_by = {c: (ok, ms, detail, at) for c, ok, ms, detail, at in latest}
    components = []
    for name in names:
        ok, ms, detail, at = latest_by.get(name, (None, None, None, None))
        timeline = []
        for i in range(count):
            begins = start + i * bucket
            n, up = cells.get((name, begins), (0, 0))
            if name == "app":  # a missing heartbeat is downtime, so compare with the number we should have had
                lo = max(begins, first_app.timestamp()) if first_app else begins
                expected = (min(now.timestamp(), begins + bucket) - lo) / interval
                timeline.append(round(min(up / expected, 1.0), 3) if expected >= 1 else None)
            else:
                timeline.append(None if n == 0 else round(up / n, 3))
        components.append(
            {
                "key": name,
                "label": LABELS.get(name, name),
                "status": "unknown" if ok is None else "up" if ok else "down",
                "latency_ms": ms,
                "detail": detail,
                "checked_at": at.isoformat() if at else None,
                "availability": availability.get(name, {}),
                "timeline": timeline,
            }
        )
    status_of = {c["key"]: c["status"] for c in components}
    others = {v for k, v in status_of.items() if k not in ("app", "database")}
    # Without the database no message can be answered; another service being unreachable only weakens some features.
    overall = "down" if status_of.get("database") == "down" else "degraded" if "down" in others else "healthy"
    return {
        "overall": overall,
        "started_at": monitor_service.STARTED_AT.isoformat(),
        "uptime_seconds": int((now - monitor_service.STARTED_AT).total_seconds()),
        "interval_seconds": interval,
        "timeline_start": start,
        "bucket_seconds": bucket,
        "components": components,
    }


async def incidents(db: AsyncSession, days: int) -> list[dict[str, Any]]:
    """Periods when a component was failing, and periods when the application itself was not running."""
    interval = settings.monitor_interval_seconds
    since = _since(days * 24)
    failing = (
        await db.execute(
            text(
                "WITH f AS (SELECT component, created_at, ok, detail, "
                "  sum(CASE WHEN ok THEN 1 ELSE 0 END) OVER (PARTITION BY component ORDER BY created_at) AS grp "
                "  FROM health_checks WHERE created_at >= :since AND component <> 'app') "
                "SELECT component, min(created_at), max(created_at), count(*), max(detail) "
                "FROM f WHERE NOT ok GROUP BY component, grp"
            ),
            {"since": since},
        )
    ).all()
    stopped = (
        await db.execute(
            text(
                "SELECT prev, created_at FROM (SELECT created_at, lag(created_at) OVER (ORDER BY created_at) AS prev "
                "FROM health_checks WHERE component = 'app' AND created_at >= :since) s "
                "WHERE created_at - prev > make_interval(secs => :gap)"
            ),
            {"since": since, "gap": interval * 2.5},
        )
    ).all()
    found = [
        {
            "component": LABELS.get(c, c),
            "kind": "failing",
            "start": s.isoformat(),
            "end": e.isoformat(),
            "seconds": int((e - s).total_seconds()) + interval,
            "detail": d,
        }
        for c, s, e, _, d in failing
    ]
    found += [
        {
            "component": LABELS["app"],
            "kind": "not running",
            "start": prev.isoformat(),
            "end": at.isoformat(),
            "seconds": int((at - prev).total_seconds()) - interval,
            "detail": "no heartbeat",
        }
        for prev, at in stopped
    ]
    return sorted(found, key=lambda i: i["start"], reverse=True)[:50]


# ---------------------------------------------------------------- traffic


async def traffic(db: AsyncSession, hours: int) -> dict[str, Any]:
    """Webhook calls (HTTP level) and answered chat messages (the agent), in equal time buckets."""
    now = datetime.now(UTC)
    bucket = max(300, hours * 3600 // 48)
    start = int((now - timedelta(hours=hours)).timestamp() // bucket * bucket)
    count = int(now.timestamp() // bucket * bucket - start) // bucket + 1
    params = {"b": bucket, "start": start}

    http = {
        int(b): (c, e, j, t, m)
        for b, c, e, j, t, m in (
            await db.execute(
                text(
                    "SELECT floor(extract(epoch FROM minute) / :b) * :b, sum(count), sum(errors), sum(rejected), "
                    "sum(total_ms), max(max_ms) FROM http_stats WHERE minute >= to_timestamp(:start) AND route = :r "
                    "GROUP BY 1"
                ),
                {**params, "r": WEBHOOK_ROUTE},
            )
        ).all()
    }
    chat = {
        int(b): row
        for b, *row in (
            await db.execute(
                text(
                    "SELECT floor(extract(epoch FROM created_at) / :b) * :b, "
                    "count(*) FILTER (WHERE event_type = 'chat_completed'), "
                    "count(*) FILTER (WHERE event_type = 'chat_failed'), "
                    "count(*) FILTER (WHERE event_type IN ('chat_blocked_input', 'chat_blocked_output')), "
                    "avg(duration_ms) FILTER (WHERE event_type = 'chat_completed'), "
                    "percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) FILTER (WHERE event_type = 'chat_completed') "
                    "FROM events WHERE created_at >= to_timestamp(:start) AND event_type = ANY(:types) GROUP BY 1"
                ),
                {**params, "types": list(CHAT_TYPES)},
            )
        ).all()
    }
    points = []
    for i in range(count):
        at = start + i * bucket
        c, e, j, t, m = http.get(at, (0, 0, 0, 0, 0))
        done, failed, blocked, avg, p95 = chat.get(at, (0, 0, 0, None, None))
        points.append(
            {
                "t": at,
                "webhook": int(c or 0),
                "webhook_errors": int(e or 0),
                "webhook_rejected": int(j or 0),
                "webhook_avg_ms": _num(t / c) if c else None,
                "chat_done": int(done),
                "chat_failed": int(failed),
                "chat_blocked": int(blocked),
                "chat_avg_ms": _num(avg),
                "chat_p95_ms": _num(p95),
            }
        )
    routes = (
        await db.execute(
            text(
                "SELECT route, sum(count), sum(errors), sum(rejected), sum(total_ms), max(max_ms) FROM http_stats "
                "WHERE minute >= :since GROUP BY route ORDER BY sum(count) DESC LIMIT 20"
            ),
            {"since": _since(hours)},
        )
    ).all()
    failures = (
        await db.execute(
            text(
                "SELECT event_type, count(*) FROM events WHERE status = 'failure' AND created_at >= :since "
                "GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
            ),
            {"since": _since(hours)},
        )
    ).all()
    return {
        "bucket_seconds": bucket,
        "points": points,
        "routes": [
            {"route": r, "count": int(c), "errors": int(e), "rejected": int(j), "avg_ms": _num(t / c) if c else None, "max_ms": m}
            for r, c, e, j, t, m in routes
        ],
        "failures": [{"event": t, "count": n} for t, n in failures],
    }


async def overview(db: AsyncSession) -> dict[str, Any]:
    """The numbers on the first page (last 24 hours, plus the employee totals)."""
    since = _since(24)
    chat = (
        await db.execute(
            text(
                "SELECT count(*) FILTER (WHERE event_type = 'chat_completed'), "
                "count(*) FILTER (WHERE event_type = 'chat_failed'), "
                "count(*) FILTER (WHERE event_type IN ('chat_blocked_input', 'chat_blocked_output')), "
                "count(*) FILTER (WHERE event_type = 'chat_rejected'), "
                "avg(duration_ms) FILTER (WHERE event_type = 'chat_completed'), "
                "percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) FILTER (WHERE event_type = 'chat_completed'), "
                "count(DISTINCT employee_id) FILTER (WHERE event_type = 'chat_completed'), "
                "coalesce(sum((details->>'input_tokens')::bigint) FILTER (WHERE event_type = 'chat_completed'), 0), "
                "coalesce(sum((details->>'output_tokens')::bigint) FILTER (WHERE event_type = 'chat_completed'), 0), "
                "coalesce(sum((details->>'tool_calls')::bigint) FILTER (WHERE event_type = 'chat_completed'), 0) "
                "FROM events WHERE created_at >= :since AND event_type = ANY(:types)"
            ),
            {"since": since, "types": list(CHAT_TYPES)},
        )
    ).one()
    done, failed, blocked, rejected, avg, p95, users, tokens_in, tokens_out, tool_calls = chat
    web = (
        await db.execute(
            text(
                "SELECT coalesce(sum(count), 0), coalesce(sum(errors), 0), coalesce(sum(rejected), 0), "
                "coalesce(sum(total_ms), 0), coalesce(max(max_ms), 0) FROM http_stats "
                "WHERE minute >= :since AND route = :r"
            ),
            {"since": since, "r": WEBHOOK_ROUTE},
        )
    ).one()
    employees = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(Employee.is_active.is_(True)),
                func.count().filter(exists().where(OAuthToken.employee_id == Employee.employee_id)),
            )
        )
    ).one()
    pending = (await db.execute(text("SELECT count(*) FROM pending_actions WHERE status = 'pending' AND expires_at > now()"))).scalar()
    total = done + failed + blocked + rejected
    return {
        "chat": {
            "total": total,
            "completed": done,
            "failed": failed,
            "blocked": blocked,
            "rejected": rejected,
            "error_rate": round(failed / total * 100, 2) if total else 0,
            "avg_ms": _num(avg),
            "p95_ms": _num(p95),
            "active_users": users,
            "input_tokens": int(tokens_in),
            "output_tokens": int(tokens_out),
            "tool_calls": int(tool_calls),
        },
        "webhook": {
            "count": int(web[0]),
            "errors": int(web[1]),
            "rejected": int(web[2]),
            "avg_ms": _num(web[3] / web[0]) if web[0] else None,
            "max_ms": int(web[4]),
        },
        "employees": {"total": employees[0], "active": employees[1], "connected": employees[2]},
        "pending_drafts": pending,
    }


async def recent_events(db: AsyncSession, limit: int, status: str | None, event_type: str | None) -> list[dict[str, Any]]:
    clauses, params = ["true"], {"limit": limit}
    if status in ("success", "failure"):
        clauses.append("e.status = :status")
        params["status"] = status
    if event_type:
        clauses.append("e.event_type = :etype")
        params["etype"] = event_type
    rows = (
        await db.execute(
            text(
                "SELECT e.id, e.created_at, e.event_type, e.status, e.employee_id, "
                "concat_ws(' ', m.first_name, m.last_name), e.duration_ms, e.details "
                f"FROM events e LEFT JOIN employees m USING (employee_id) WHERE {' AND '.join(clauses)} "
                "ORDER BY e.created_at DESC LIMIT :limit"
            ),
            params,
        )
    ).all()
    return [
        {"id": i, "at": at.isoformat(), "type": t, "status": s, "employee_id": eid, "employee": name or None, "duration_ms": ms, "details": d}
        for i, at, t, s, eid, name, ms, d in rows
    ]


async def event_types(db: AsyncSession) -> list[str]:
    return list((await db.execute(text("SELECT DISTINCT event_type FROM events ORDER BY 1"))).scalars())


# ---------------------------------------------------------------- employees

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_IMPORT_ROWS = 5000
ALIASES = {
    "id": "employee_id", "emp_id": "employee_id", "employeeid": "employee_id", "firstname": "first_name",
    "first": "first_name", "lastname": "last_name", "last": "last_name", "phone": "phone_number",
    "mobile": "phone_number", "phone_no": "phone_number", "active": "is_active", "e-mail": "email", "mail": "email",
}
REQUIRED = ("employee_id", "first_name", "last_name", "email")
COLUMNS = REQUIRED + ("phone_number", "is_active")


class Invalid(ValueError):
    """The details of one employee are not acceptable. The message is shown to the admin."""


def clean_employee(raw: dict[str, Any], partial: bool = False) -> dict[str, Any]:
    """Check and tidy one employee's details. `partial` allows missing fields (for an edit)."""
    out: dict[str, Any] = {}
    if "employee_id" in raw:
        try:
            out["employee_id"] = int(str(raw["employee_id"]).strip())
        except ValueError:
            raise Invalid("Employee ID must be a number") from None
        if not 0 < out["employee_id"] < 2**31:
            raise Invalid("Employee ID is out of range")
    for key, label in (("first_name", "First name"), ("last_name", "Last name")):
        if key in raw:
            value = str(raw[key] or "").strip()
            if not value or len(value) > 100:
                raise Invalid(f"{label} is required (up to 100 characters)")
            out[key] = value
    if "email" in raw:
        value = str(raw["email"] or "").strip().lower()
        if not EMAIL.match(value) or len(value) > 320:
            raise Invalid("Email address is not valid")
        out["email"] = value
    if "phone_number" in raw:
        digits = re.sub(r"[\s\-().+]", "", str(raw["phone_number"] or ""))
        if digits and not re.fullmatch(r"[0-9]{10,15}", digits):
            raise Invalid("Phone number must be 10-15 digits with the country code, e.g. 919876543210")
        out["phone_number"] = digits or None
    if "is_active" in raw:
        value = raw["is_active"]
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in ("", "true", "1", "yes", "y", "active"):
                value = True
            elif lowered in ("false", "0", "no", "n", "inactive"):
                value = False
            else:
                raise Invalid("Active must be true or false")
        out["is_active"] = bool(value)
    if not partial:
        missing = [k for k in REQUIRED if k not in out]
        if missing:
            raise Invalid("Missing: " + ", ".join(missing))
    return out


async def list_employees(db: AsyncSession, q: str, state: str, page: int, size: int) -> dict[str, Any]:
    connected = exists().where(OAuthToken.employee_id == Employee.employee_id)
    last_seen = select(func.max(MessageHistory.created_at)).where(MessageHistory.employee_id == Employee.employee_id).scalar_subquery()
    where = []
    if q.strip():
        like = "%" + re.sub(r"([\\%_])", r"\\\1", q.strip().lower()) + "%"
        where.append(
            or_(
                func.lower(Employee.first_name).like(like, escape="\\"),
                func.lower(Employee.last_name).like(like, escape="\\"),
                func.lower(Employee.email).like(like, escape="\\"),
                func.coalesce(Employee.phone_number, "").like(like, escape="\\"),
                cast(Employee.employee_id, String).like(like, escape="\\"),
            )
        )
    if state == "active":
        where.append(Employee.is_active.is_(True))
    elif state == "inactive":
        where.append(Employee.is_active.is_(False))
    total = (await db.execute(select(func.count()).select_from(Employee).where(*where))).scalar_one()
    rows = (
        await db.execute(
            select(Employee, connected, last_seen)
            .where(*where)
            .order_by(Employee.first_name, Employee.last_name)
            .limit(size)
            .offset((page - 1) * size)
        )
    ).all()
    return {
        "total": total,
        "items": [
            {
                "employee_id": e.employee_id, "first_name": e.first_name, "last_name": e.last_name, "email": e.email,
                "phone_number": e.phone_number, "is_active": e.is_active, "connected": bool(c),
                "last_message_at": seen.isoformat() if seen else None, "created_at": e.created_at.isoformat(),
            }
            for e, c, seen in rows
        ],
    }


async def export_csv(db: AsyncSession) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(COLUMNS)
    for e in (await db.execute(select(Employee).order_by(Employee.employee_id))).scalars():
        # A cell starting with = + - @ would run as a formula when opened in Excel: prefix it with a quote.
        safe = [f"'{v}" if v and (v[0] in "=+-@" or v[0].isspace()) else v
                for v in (str(e.employee_id), e.first_name, e.last_name, e.email, e.phone_number or "")]
        writer.writerow([*safe, str(e.is_active).lower()])
    return out.getvalue()


TEMPLATE_CSV = "employee_id,first_name,last_name,email,phone_number,is_active\n210001,Priya,Sharma,priya.sharma@gwcdata.ai,919876543210,true\n"


async def import_csv(db: AsyncSession, content: str, existing: str, dry_run: bool) -> dict[str, Any]:
    """Add (and optionally update) employees from CSV text. `existing`: "skip" or "update" an ID already in the table.

    A dry run changes nothing and reports what would happen. Rows with a problem are skipped; the others go in.
    """
    reader = csv.reader(io.StringIO(content.lstrip("﻿")))
    try:
        header = [ALIASES.get(h.strip().lower().replace(" ", "_"), h.strip().lower().replace(" ", "_")) for h in next(reader)]
    except StopIteration:
        raise Invalid("The file is empty") from None
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        raise Invalid("The first row must name the columns. Missing: " + ", ".join(missing))

    errors: list[dict[str, Any]] = []
    rows: list[tuple[int, dict[str, Any]]] = []
    seen = {"employee_id": set(), "email": set(), "phone_number": set()}
    for line, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue
        if len(rows) + len(errors) >= MAX_IMPORT_ROWS:
            raise Invalid(f"Too many rows: the limit is {MAX_IMPORT_ROWS} per file")
        try:
            row = clean_employee({h: v for h, v in zip(header, values) if h in COLUMNS})
            for key in seen:  # the same value twice in one file
                if row.get(key) is not None and row[key] in seen[key]:
                    raise Invalid(f"Duplicate {key.replace('_', ' ')} in the file")
        except Invalid as exc:
            errors.append({"line": line, "message": str(exc)})
            continue
        for key in seen:
            if row.get(key) is not None:
                seen[key].add(row[key])
        rows.append((line, row))

    ids = [r["employee_id"] for _, r in rows]
    current = {e.employee_id: e for e in (await db.execute(select(Employee).where(Employee.employee_id.in_(ids)))).scalars()}
    emails = {r["email"] for _, r in rows}
    phones = {r["phone_number"] for _, r in rows if r["phone_number"]}
    owner_email = dict((await db.execute(select(Employee.email, Employee.employee_id).where(Employee.email.in_(emails)))).all())
    owner_phone = dict((await db.execute(select(Employee.phone_number, Employee.employee_id).where(Employee.phone_number.in_(phones)))).all())

    created = updated = skipped = 0
    to_add: list[Employee] = []
    for line, row in rows:
        clash = [
            f"{label} already belongs to employee {owner}"
            for label, owner in (("Email", owner_email.get(row["email"])), ("Phone number", owner_phone.get(row["phone_number"])))
            if owner is not None and owner != row["employee_id"]
        ]
        if clash:
            errors.append({"line": line, "message": "; ".join(clash)})
            continue
        known = current.get(row["employee_id"])
        if known is None:
            created += 1
            row.setdefault("is_active", True)
            to_add.append(Employee(**row))
        elif existing == "update":
            updated += 1
            for key, value in row.items():
                setattr(known, key, value)
        else:
            skipped += 1
    if dry_run:
        await db.rollback()
    else:
        db.add_all(to_add)
        await db.commit()
    errors.sort(key=lambda e: e["line"])
    return {
        "dry_run": dry_run, "created": created, "updated": updated, "skipped_existing": skipped,
        "error_count": len(errors), "errors": errors[:100],
    }
