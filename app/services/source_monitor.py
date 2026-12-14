"""Real-time per-user job platform directory & health telemetry monitor."""

from __future__ import annotations

import asyncio
import json
import time
import urllib.request
from typing import Any

from app.db import get_conn, get_setting, utc_now
from app.services.browser_filler import playwright_status
from app.services.job_discovery import (
    _fetch_arbeitnow,
    _fetch_ashby_board,
    _fetch_greenhouse_board,
    _fetch_himalayas,
    _fetch_hiring_cafe_mcp,
    _fetch_hn_jobs,
    _fetch_jobicy,
    _fetch_lever_board,
    _fetch_remoteok,
    _fetch_remotive,
    _fetch_rss_feed,
    _fetch_smartrecruiters_board,
    _fetch_themuse,
    _fetch_workable_board,
)


def list_job_sources(user_id: int = 1) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM job_sources WHERE user_id = ? ORDER BY enabled DESC, name ASC", (user_id,)
        ).fetchall()
        logs = conn.execute(
            "SELECT * FROM source_check_logs WHERE user_id = ? ORDER BY id DESC LIMIT 40", (user_id,)
        ).fetchall()

    items = []
    summary = {"total": 0, "enabled": 0, "healthy": 0, "degraded": 0, "down": 0, "untested": 0, "total_jobs_pulled": 0}
    for r in rows:
        d = dict(r)
        d["config"] = json.loads(d.pop("config_json") or "{}")
        d["enabled"] = bool(d["enabled"])
        items.append(d)
        summary["total"] += 1
        if d["enabled"]:
            summary["enabled"] += 1
        st = d["last_status"]
        if st in summary:
            summary[st] += 1
        summary["total_jobs_pulled"] += int(d["total_jobs_pulled"] or 0)

    return {"summary": summary, "sources": items, "recent_logs": [dict(l) for l in logs]}


def record_source_check(
    source_key: str,
    status: str,
    latency_ms: int,
    jobs_found: int,
    error_message: str = "",
    user_id: int = 1,
) -> None:
    now = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT total_jobs_pulled, consecutive_failures FROM job_sources WHERE user_id = ? AND source_key = ?",
            (user_id, source_key),
        ).fetchone()
        if row:
            total_pulled = int(row["total_jobs_pulled"] or 0) + max(0, jobs_found)
            failures = 0 if status == "healthy" else int(row["consecutive_failures"] or 0) + 1
            conn.execute(
                """
                UPDATE job_sources
                SET last_status = ?, last_latency_ms = ?, last_jobs_found = ?,
                    total_jobs_pulled = ?, consecutive_failures = ?, last_error = ?,
                    last_checked_at = ?, updated_at = ?
                WHERE user_id = ? AND source_key = ?
                """,
                (status, latency_ms, jobs_found, total_pulled, failures, error_message[:300], now, now, user_id, source_key),
            )
        conn.execute(
            """
            INSERT INTO source_check_logs (user_id, source_key, status, latency_ms, jobs_found, error_message, checked_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, source_key, status, latency_ms, jobs_found, error_message[:300], now),
        )


def _probe_http_portal(url: str) -> int:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AutoJobApply/2.0"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status


async def check_single_source(source_row: dict[str, Any], query: str = "Engineer", user_id: int = 1) -> dict[str, Any]:
    adapter = source_row["adapter"]
    source_key = source_row["source_key"]
    config = source_row.get("config") or {}
    connections = get_setting("connections", user_id=user_id)
    t0 = time.perf_counter()

    try:
        jobs_found = 0
        note = ""
        if adapter == "remotive":
            jobs_found = len(await asyncio.to_thread(_fetch_remotive, query, 3))
        elif adapter == "himalayas":
            jobs_found = len(await asyncio.to_thread(_fetch_himalayas, query, 3))
        elif adapter == "remoteok":
            jobs_found = len(await asyncio.to_thread(_fetch_remoteok, query, 3))
        elif adapter == "arbeitnow":
            jobs_found = len(await asyncio.to_thread(_fetch_arbeitnow, query, 3))
        elif adapter == "jobicy":
            jobs_found = len(await asyncio.to_thread(_fetch_jobicy, query, 3))
        elif adapter == "themuse":
            jobs_found = len(await asyncio.to_thread(_fetch_themuse, query, 3))
        elif adapter == "hn_jobs":
            jobs_found = len(await asyncio.to_thread(_fetch_hn_jobs, query, 3))
        elif adapter == "weworkremotely":
            jobs_found = len(await asyncio.to_thread(_fetch_rss_feed, "https://weworkremotely.com/remote-jobs.rss", "weworkremotely", query, 3))
        elif adapter == "hiring_cafe":
            jobs_found = len(await asyncio.to_thread(_fetch_hiring_cafe_mcp, query, 3))
        elif adapter == "greenhouse":
            slug = (connections.get("greenhouse_boards") or ["stripe"])[0]
            jobs_found = len(await asyncio.to_thread(_fetch_greenhouse_board, slug, query, 3))
        elif adapter == "lever":
            slug = (connections.get("lever_boards") or ["mistral"])[0]
            jobs_found = len(await asyncio.to_thread(_fetch_lever_board, slug, query, 3))
        elif adapter == "ashby":
            slug = (connections.get("ashby_boards") or ["linear"])[0]
            jobs_found = len(await asyncio.to_thread(_fetch_ashby_board, slug, query, 3))
        elif adapter == "smartrecruiters":
            slug = (connections.get("smartrecruiters_boards") or ["Visa"])[0]
            jobs_found = len(await asyncio.to_thread(_fetch_smartrecruiters_board, slug, query, 3))
        elif adapter == "workable":
            boards = connections.get("workable_boards") or []
            if not boards:
                latency_ms = int((time.perf_counter() - t0) * 1000)
                record_source_check(source_key, "degraded", latency_ms, 0, "Add company slugs in Workable boards to activate.", user_id=user_id)
                return {"source_key": source_key, "status": "degraded", "latency_ms": latency_ms, "jobs_found": 0}
            jobs_found = len(await asyncio.to_thread(_fetch_workable_board, boards[0], query, 3))
        elif adapter == "rss":
            feed_url = config.get("feed_url") or source_row["website_url"]
            jobs_found = len(await asyncio.to_thread(_fetch_rss_feed, feed_url, source_key, query, 3))
        elif adapter == "playwright_portal":
            pw = playwright_status(user_id)
            if not pw["installed"]:
                latency_ms = int((time.perf_counter() - t0) * 1000)
                note = "Requires Playwright + login session ('Launch Login Browser')."
                record_source_check(source_key, "degraded", latency_ms, 0, note, user_id=user_id)
                return {"source_key": source_key, "status": "degraded", "latency_ms": latency_ms, "jobs_found": 0, "error": note}
            status_code = await asyncio.to_thread(_probe_http_portal, source_row["website_url"])
            note = f"Portal reachable (HTTP {status_code}). Use Import URL or Playwright login session."
        else:
            status_code = await asyncio.to_thread(_probe_http_portal, source_row["website_url"])
            note = f"HTTP {status_code} reachable"

        latency_ms = int((time.perf_counter() - t0) * 1000)
        record_source_check(source_key, "healthy", latency_ms, jobs_found, note, user_id=user_id)
        return {"source_key": source_key, "status": "healthy", "latency_ms": latency_ms, "jobs_found": jobs_found, "error": note}
    except Exception as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        err = str(exc)[:260]
        status = "degraded" if ("403" in err or "401" in err or "SSL" in err) else "down"
        record_source_check(source_key, status, latency_ms, 0, err, user_id=user_id)
        return {"source_key": source_key, "status": status, "latency_ms": latency_ms, "jobs_found": 0, "error": err}


async def monitor_all_sources(only_enabled: bool = False, user_id: int = 1) -> dict[str, Any]:
    data = list_job_sources(user_id=user_id)
    targets = [s for s in data["sources"] if (not only_enabled or s["enabled"])]
    results = await asyncio.gather(*(check_single_source(src, user_id=user_id) for src in targets), return_exceptions=True)
    checked = [r for r in results if isinstance(r, dict)]
    return {"checked_count": len(checked), "results": checked, "directory": list_job_sources(user_id=user_id)}
