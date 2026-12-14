"""Autonomous per-user background Auto-Pilot worker."""

from __future__ import annotations

import asyncio
from typing import Any

from app.db import get_conn, get_setting, utc_now
from app.services.job_discovery import discover_jobs
from app.services.notifier import send_approval_notification
from app.services.pipeline import approve_and_submit_job, get_active_resume, prepare_single_job, upsert_job

_worker_task: asyncio.Task | None = None
_run_lock = asyncio.Lock()
_runtime_state: dict[str, Any] = {
    "running": False,
    "last_run_at": "",
    "last_summary": "",
    "next_check_note": "Scheduled worker idle",
}


def get_autopilot_state(user_id: int = 1) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM autopilot_runs WHERE user_id = ? ORDER BY id DESC LIMIT 15", (user_id,)
        ).fetchall()
    return {
        **_runtime_state,
        "recent_runs": [dict(r) for r in rows],
    }


async def run_autopilot_cycle(trigger: str = "manual", custom_query: str = "", user_id: int = 1) -> dict[str, Any]:
    if _run_lock.locked():
        return {"ok": False, "message": "An Auto-Pilot cycle is already running."}

    async with _run_lock:
        _runtime_state["running"] = True
        started_at = utc_now()
        discovered_count = 0
        prepared_count = 0
        submitted_count = 0
        status = "completed"
        summary_parts: list[str] = []

        try:
            resume = get_active_resume(user_id=user_id)
            if not resume:
                raise RuntimeError("No active LaTeX resume found.")
            profile = get_setting("profile", user_id=user_id)
            connections = get_setting("connections", user_id=user_id)

            queries = [custom_query.strip()] if custom_query.strip() else [
                q.strip() for q in (profile.get("target_roles") or "Software Engineer").split(",") if q.strip()
            ][:2]

            seen_new = 0
            for q in queries:
                res = await discover_jobs(
                    query=q,
                    connections=connections,
                    parsed_resume=resume["parsed"],
                    profile=profile,
                    max_per_source=8,
                    user_id=user_id,
                )
                for job in res["jobs"]:
                    _jid, is_new = upsert_job(job, user_id=user_id)
                    discovered_count += 1
                    if is_new:
                        seen_new += 1

            min_score = float(connections.get("min_match_score") or 40)
            max_prepare = int(connections.get("autopilot_max_prepare") or 5)
            with get_conn() as conn:
                candidates = conn.execute(
                    """
                    SELECT id, title, company, match_score FROM jobs
                    WHERE user_id = ? AND status = 'discovered' AND match_score >= ?
                    ORDER BY match_score DESC
                    LIMIT ?
                    """,
                    (user_id, min_score, max_prepare),
                ).fetchall()

            prepared_titles: list[str] = []
            for cand in candidates:
                prep = await prepare_single_job(cand["id"], user_id=user_id)
                prepared_count += 1
                prepared_titles.append(f"{cand['title']} @ {cand['company']} ({cand['match_score']}%)")

                if (
                    connections.get("autopilot_auto_submit")
                    and prep["status"] == "filled_pending_approval"
                    and float(cand["match_score"]) >= float(connections.get("autopilot_auto_submit_threshold") or 92)
                ):
                    sub = await approve_and_submit_job(cand["id"], user_id=user_id, actor="Auto-Pilot")
                    if sub.get("status") == "submitted":
                        submitted_count += 1

            summary_parts.append(
                f"Scanned {', '.join(queries)}: {discovered_count} roles ({seen_new} new), pre-filled {prepared_count}, auto-submitted {submitted_count}."
            )

            if prepared_count > 0 and connections.get("smtp_enabled"):
                send_approval_notification(
                    connections,
                    subject=f"AutoJobApply: {prepared_count} pre-filled job(s) ready for your Yes",
                    body="New pre-filled applications are waiting in your Approval Queue:\n\n- "
                    + "\n- ".join(prepared_titles)
                    + "\n\nSign in to your AutoJobApply dashboard to review and approve.",
                )
        except Exception as exc:
            status = "failed"
            summary_parts.append(f"Error: {exc}")
        finally:
            finished_at = utc_now()
            summary = " ".join(summary_parts)
            with get_conn() as conn:
                conn.execute(
                    """
                    INSERT INTO autopilot_runs (
                        user_id, trigger, query, discovered_count, prepared_count, submitted_count,
                        status, summary, started_at, finished_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        trigger,
                        custom_query or "target_roles",
                        discovered_count,
                        prepared_count,
                        submitted_count,
                        status,
                        summary,
                        started_at,
                        finished_at,
                    ),
                )
            _runtime_state["running"] = False
            _runtime_state["last_run_at"] = finished_at
            _runtime_state["last_summary"] = summary

        return {
            "ok": status == "completed",
            "discovered_count": discovered_count,
            "prepared_count": prepared_count,
            "submitted_count": submitted_count,
            "summary": summary,
        }


async def _scheduler_loop() -> None:
    while True:
        try:
            with get_conn() as conn:
                user_rows = conn.execute("SELECT id FROM users WHERE is_active = 1").fetchall()
            ran_any = False
            min_interval = 60
            for ur in user_rows:
                uid = ur["id"]
                connections = get_setting("connections", user_id=uid)
                if connections.get("autopilot_enabled"):
                    ran_any = True
                    min_interval = min(min_interval, max(5, int(connections.get("autopilot_interval_minutes") or 60)))
                    _runtime_state["next_check_note"] = f"Auto-Pilot active (every {min_interval}m)"
                    await run_autopilot_cycle(trigger="scheduled", user_id=uid)
            if ran_any:
                await asyncio.sleep(min_interval * 60)
            else:
                _runtime_state["next_check_note"] = "Auto-Pilot paused (enable in Auto-Pilot tab)"
                await asyncio.sleep(25)
        except asyncio.CancelledError:
            break
        except Exception:
            await asyncio.sleep(30)


def start_autopilot_loop() -> None:
    global _worker_task
    if _worker_task is None or _worker_task.done():
        _worker_task = asyncio.create_task(_scheduler_loop())


async def stop_autopilot_loop() -> None:
    global _worker_task
    if _worker_task and not _worker_task.done():
        _worker_task.cancel()
        try:
            await _worker_task
        except asyncio.CancelledError:
            pass
    _worker_task = None
