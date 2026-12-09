"""LiteLLM gateway details for the admin dashboard.

Live details come from the proxy's own endpoints (model list, routing settings, Prometheus counters, MCP servers).
The proxy keeps its counters in memory and resets them on a restart, so the monitor also saves a snapshot of the
counters into the database every cycle; the dashboard turns those snapshots into history (requests, failures, fallbacks,
tokens and latency per model over time). No prompt or answer text is ever read: the proxy does not keep any.
"""

import asyncio
import logging
import re
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import GatewaySample

logger = logging.getLogger(__name__)

HEALTH_CHECK_KEY = "litellm-internal-health-check"  # the proxy's own test calls: not real traffic
STATES = {0: "healthy", 1: "partial outage", 2: "outage"}
_LABEL = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')
_ids: tuple[float, dict[str, str]] = (0.0, {})  # model_id -> model group, refreshed every few minutes


def configured() -> bool:
    return bool(settings.litellm_base_url and settings.litellm_api_key)


def base_url() -> str:
    return (settings.litellm_base_url or "").rstrip("/").removesuffix("/v1")


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.litellm_api_key.get_secret_value()}"} if settings.litellm_api_key else {}


def parse_metrics(body: str) -> list[tuple[str, dict[str, str], float]]:
    """Prometheus text format -> (name, labels, value)."""
    out = []
    for line in body.splitlines():
        if not line or line[0] == "#":
            continue
        head, _, value = line.rpartition(" ")
        try:
            out.append((head.split("{", 1)[0], dict(_LABEL.findall(head)), float(value)))
        except ValueError:
            continue
    return out


def aggregate(samples: list[tuple[str, dict[str, str], float]], id_to_group: dict[str, str]) -> dict[str, Any]:
    """Counters since the proxy started, per model group, plus the failure and fallback breakdowns."""
    groups: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    failures: dict[tuple[str, str, str], float] = defaultdict(float)
    fallbacks: dict[tuple[str, str, str, str], float] = defaultdict(float)
    received: dict[str, float] = defaultdict(float)
    by_status: dict[str, float] = defaultdict(float)
    states: dict[str, int] = {}
    extra: dict[str, float] = {}
    for name, labels, value in samples:
        if name == "litellm_deployment_state":
            if group := id_to_group.get(labels.get("model_id", "")):
                states[group] = int(value)
            continue
        if name == "litellm_in_flight_requests":
            extra["in_flight"] = value
            continue
        if labels.get("api_key_alias") == HEALTH_CHECK_KEY:
            continue
        group = labels.get("model_group") or id_to_group.get(labels.get("model_id", ""))
        if name == "litellm_deployment_total_requests_total" and group:
            groups[group]["requests"] += value
        elif name == "litellm_deployment_success_responses_total" and group:
            groups[group]["success"] += value
        elif name == "litellm_deployment_failure_responses_total" and group:
            groups[group]["failures"] += value
            failures[(group, labels.get("exception_class", "?"), labels.get("exception_status", "?"))] += value
        elif name == "litellm_input_tokens_metric_total" and (g := id_to_group.get(labels.get("model_id", ""))):
            groups[g]["input_tokens"] += value
        elif name == "litellm_output_tokens_metric_total" and (g := id_to_group.get(labels.get("model_id", ""))):
            groups[g]["output_tokens"] += value
        elif name == "litellm_llm_api_latency_metric_sum" and group:
            groups[group]["latency_sum"] += value
        elif name == "litellm_llm_api_latency_metric_count" and group:
            groups[group]["latency_count"] += value
        elif name == "litellm_deployment_successful_fallbacks_total":
            requested = labels.get("requested_model") or "?"
            groups[requested]["fallbacks"] += value
            fallbacks[(requested, labels.get("fallback_model", "?"), labels.get("exception_class", "?"), labels.get("exception_status", "?"))] += value
        elif name == "litellm_proxy_total_requests_metric_total":
            if labels.get("requested_model"):  # the proxy's own calls have none
                received[labels["requested_model"]] += value
                by_status[labels.get("status_code") or "?"] += value
    return {
        "groups": {g: dict(v) for g, v in groups.items()},
        "failures": [{"model": g, "error": c, "status": s, "count": int(n)} for (g, c, s), n in sorted(failures.items(), key=lambda i: -i[1])],
        "fallbacks": [
            {"from": a, "to": b, "error": c, "status": s, "count": int(n)} for (a, b, c, s), n in sorted(fallbacks.items(), key=lambda i: -i[1])
        ],
        "received": {k: int(v) for k, v in received.items()},
        "by_status": {k: int(v) for k, v in by_status.items()},
        "states": states,
        "in_flight": int(extra.get("in_flight", 0)),
    }


async def _get(client: httpx.AsyncClient, path: str) -> httpx.Response:
    response = await client.get(base_url() + path, headers=_headers())
    response.raise_for_status()
    return response


def _models(model_info: dict[str, Any]) -> list[dict[str, Any]]:
    found = []
    for item in model_info.get("data", []):
        params, info = item.get("litellm_params", {}), item.get("model_info", {})
        underlying = str(params.get("model", ""))
        price_in, price_out = info.get("input_cost_per_token"), info.get("output_cost_per_token")
        found.append(
            {
                "group": item.get("model_name"),
                "id": info.get("id"),
                "provider": underlying.split("/")[0] if "/" in underlying else "",
                "underlying": underlying,
                "rpm": params.get("rpm"),
                "tpm": params.get("tpm"),
                "timeout": params.get("timeout"),
                "context": info.get("max_input_tokens"),
                "max_output": info.get("max_output_tokens"),
                "price_in": round(price_in * 1e6, 4) if price_in else None,  # US$ per million tokens
                "price_out": round(price_out * 1e6, 4) if price_out else None,
            }
        )
    return found


async def _id_map(client: httpx.AsyncClient) -> dict[str, str]:
    global _ids
    if time.monotonic() - _ids[0] > 300 or not _ids[1]:
        models = _models((await _get(client, "/model/info")).json())
        _ids = (time.monotonic(), {m["id"]: m["group"] for m in models if m["id"] and m["group"]})
    return _ids[1]


async def snapshot(client: httpx.AsyncClient) -> None:
    """Save the proxy's current counters (called by the monitor every cycle)."""
    if not configured():
        return
    ids = await _id_map(client)
    agg = aggregate(parse_metrics((await _get(client, "/metrics/")).text), ids)
    rows = []
    for group in sorted(set(ids.values())):
        v = agg["groups"].get(group, {})
        rows.append(
            GatewaySample(
                model_group=group, requests=int(v.get("requests", 0)), failures=int(v.get("failures", 0)),
                fallbacks=int(v.get("fallbacks", 0)), input_tokens=int(v.get("input_tokens", 0)),
                output_tokens=int(v.get("output_tokens", 0)), latency_sum=v.get("latency_sum", 0.0),
                latency_count=int(v.get("latency_count", 0)),
            )
        )
    async with SessionLocal() as db:
        db.add_all(rows)
        await db.commit()


async def purge(db: AsyncSession, cutoff: datetime) -> None:
    await db.execute(text("DELETE FROM gateway_samples WHERE created_at < :c"), {"c": cutoff})


# ---------------------------------------------------------------- what the dashboard shows


async def _history(db: AsyncSession, hours: int, groups: list[str]) -> dict[str, Any]:
    """Per-bucket increases of the saved counters. A counter that goes down means the proxy restarted: count from 0."""
    now = datetime.now(UTC)
    bucket = max(300, hours * 3600 // 48)
    start = int((now - timedelta(hours=hours)).timestamp() // bucket * bucket)
    count = int(now.timestamp() // bucket * bucket - start) // bucket + 1
    columns = ("requests", "failures", "fallbacks", "input_tokens", "output_tokens", "latency_sum", "latency_count")
    deltas = ", ".join(
        f"CASE WHEN prev_{c} IS NULL THEN 0 WHEN {c} >= prev_{c} THEN {c} - prev_{c} ELSE {c} END AS d_{c}" for c in columns
    )
    prevs = ", ".join(f"lag({c}) OVER w AS prev_{c}" for c in columns)
    sums = ", ".join(f"sum(d_{c}) AS {c}" for c in columns)
    rows = (
        await db.execute(
            text(
                f"WITH s AS (SELECT created_at, model_group, {', '.join(columns)}, {prevs} FROM gateway_samples "
                f"WHERE created_at >= to_timestamp(:start) - interval '15 minutes' "
                f"WINDOW w AS (PARTITION BY model_group ORDER BY created_at)), "
                f"d AS (SELECT created_at, model_group, {deltas} FROM s) "
                f"SELECT floor(extract(epoch FROM created_at) / :b) * :b AS bucket, model_group, {sums} "
                f"FROM d WHERE created_at >= to_timestamp(:start) GROUP BY 1, 2"
            ),
            {"b": bucket, "start": start},
        )
    ).all()
    cells: dict[tuple[int, str], dict[str, float]] = {(int(r[0]), r[1]): dict(zip(columns, map(float, r[2:]))) for r in rows}
    points = []
    totals: dict[str, dict[str, float]] = {g: defaultdict(float) for g in groups}
    for i in range(count):
        at = start + i * bucket
        point: dict[str, Any] = {"t": at}
        for g in groups:
            c = cells.get((at, g), {})
            point[f"req_{g}"] = int(c.get("requests", 0))
            point[f"fail_{g}"] = int(c.get("failures", 0))
            point[f"fb_{g}"] = int(c.get("fallbacks", 0))
            point[f"tin_{g}"] = int(c.get("input_tokens", 0))
            point[f"tout_{g}"] = int(c.get("output_tokens", 0))
            n = c.get("latency_count", 0)
            point[f"lat_{g}"] = round(c.get("latency_sum", 0) / n * 1000) if n else None
            for k, v in c.items():
                totals[g][k] += v
        points.append(point)
    return {"bucket_seconds": bucket, "points": points, "totals": {g: dict(v) for g, v in totals.items()}}


async def _mcp(db: AsyncSession, hours: int, servers: list[dict[str, Any]]) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(hours=hours)
    tools = (
        await db.execute(
            text(
                "SELECT tool, kind, count(*), count(*) FILTER (WHERE status = 'failure'), avg(duration_ms), "
                "percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms), max(created_at) "
                "FROM mcp_events WHERE created_at >= :since GROUP BY tool, kind ORDER BY count(*) DESC"
            ),
            {"since": since},
        )
    ).all()
    errors = (
        await db.execute(
            text(
                "SELECT tool, error, count(*) FROM mcp_events WHERE status = 'failure' AND created_at >= :since "
                "GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 8"
            ),
            {"since": since},
        )
    ).all()
    return {
        "gateway_in_use": bool(settings.mcp_gateway_url),
        "gateway_url": settings.mcp_gateway_url,
        "server_url": settings.microsoft_mcp_url,
        "servers": servers,
        "tools": [
            {"tool": t, "kind": k, "calls": n, "failures": f, "avg_ms": round(a) if a is not None else None,
             "p95_ms": round(p) if p is not None else None, "last": last.isoformat()}
            for t, k, n, f, a, p, last in tools
        ],
        "errors": [{"tool": t, "error": e, "count": n} for t, e, n in errors],
    }


async def details(db: AsyncSession, hours: int) -> dict[str, Any]:
    """Everything on the LLM gateway page."""
    result: dict[str, Any] = {"configured": configured(), "reachable": False, "error": None, "hours": hours}
    uptime = (
        await db.execute(
            text(
                "SELECT count(*), count(*) FILTER (WHERE ok) FROM health_checks "
                "WHERE component = 'llm_gateway' AND created_at >= :since"
            ),
            {"since": datetime.now(UTC) - timedelta(hours=hours)},
        )
    ).one()
    result["uptime_percent"] = round(uptime[1] / uptime[0] * 100, 2) if uptime[0] else None
    if not configured():
        result["mcp"] = await _mcp(db, hours, [])
        return result

    live: dict[str, Any] = {}
    servers: list[dict[str, Any]] = []
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            names = ("model_info", "settings", "metrics", "cache", "mcp")
            paths = ("/model/info", "/get/config/callbacks", "/metrics/", "/cache/ping", "/v1/mcp/server")
            replies = await asyncio.gather(*(_get(client, p) for p in paths), return_exceptions=True)
            if all(isinstance(r, Exception) for r in replies):
                raise next(iter(replies))
            live = {n: r for n, r in zip(names, replies) if not isinstance(r, Exception)}
        result["reachable"] = True
    except Exception as exc:
        result["error"] = type(exc).__name__

    groups: list[str] = []
    if "model_info" in live:
        models = _models(live["model_info"].json())
        ids = {m["id"]: m["group"] for m in models if m["id"]}
        agg = aggregate(parse_metrics(live["metrics"].text) if "metrics" in live else [], ids)
        groups = list(dict.fromkeys(m["group"] for m in models))
        for m in models:
            v = agg["groups"].get(m["group"], {})
            n = v.get("latency_count", 0)
            tokens_in, tokens_out = v.get("input_tokens", 0), v.get("output_tokens", 0)
            m.update(
                state=STATES.get(agg["states"].get(m["group"], 0), "healthy"),
                requests=int(v.get("requests", 0)), success=int(v.get("success", 0)), failures=int(v.get("failures", 0)),
                fallbacks=int(v.get("fallbacks", 0)), avg_ms=round(v.get("latency_sum", 0) / n * 1000) if n else None,
                input_tokens=int(tokens_in), output_tokens=int(tokens_out),
                cost=round((tokens_in * (m["price_in"] or 0) + tokens_out * (m["price_out"] or 0)) / 1e6, 4) if m["price_in"] else None,
            )
        result.update(models=models, failures=agg["failures"], fallbacks=agg["fallbacks"], received=agg["received"],
                      by_status=agg["by_status"], in_flight=agg["in_flight"])
    if "settings" in live:
        data = live["settings"].json()
        router = data.get("router_settings", {})
        result["routing"] = {
            "strategy": router.get("routing_strategy"), "retries": router.get("num_retries"),
            "timeout": router.get("timeout"), "allowed_fails": router.get("allowed_fails"),
            "cooldown": router.get("cooldown_time"), "retry_policy": {k: v for k, v in (router.get("retry_policy") or {}).items() if v is not None},
            "fallbacks": router.get("fallbacks") or [],
            "context_window_fallbacks": router.get("context_window_fallbacks"),
            "callbacks": sorted({f"{c.get('name')} ({c.get('type')})" for c in data.get("callbacks", [])}),
        }
    if "cache" in live:
        cache = live["cache"].json()
        params = cache.get("litellm_cache_params")
        ttl = re.search(r'"ttl": (\d+)', params) if isinstance(params, str) else None
        result["cache"] = {"status": cache.get("status"), "type": cache.get("cache_type"), "ttl": int(ttl.group(1)) if ttl else None}
    if "mcp" in live:
        servers = [
            {"name": s.get("server_name"), "url": s.get("url"), "transport": s.get("transport"),
             "forwarded_headers": s.get("extra_headers") or [], "status": s.get("status")}
            for s in live["mcp"].json()
        ]
    result["history"] = await _history(db, hours, groups or sorted({g for (g,) in (await db.execute(text("SELECT DISTINCT model_group FROM gateway_samples"))).all()}))
    result["mcp"] = await _mcp(db, hours, servers)
    return result


async def check_models() -> list[dict[str, Any]]:
    """Ask the proxy to test every model with a tiny request (the proxy's own /health). Costs a few tokens."""
    async with httpx.AsyncClient(timeout=90) as client:
        data = (await _get(client, "/health")).json()
    ids = {}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            ids = await _id_map(client)
    except Exception:
        pass
    found = [{"model": e.get("model"), "group": ids.get(e.get("model_id", "")), "ok": True, "error": None} for e in data.get("healthy_endpoints", [])]
    found += [
        {"model": e.get("model"), "group": ids.get(e.get("model_id", "")), "ok": False,
         "error": re.sub(r"\s+", " ", str(e.get("error", "")))[:200], "status": e.get("exception_status")}
        for e in data.get("unhealthy_endpoints", [])
    ]
    return found
