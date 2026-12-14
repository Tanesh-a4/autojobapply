"""Unified per-user application preparation, upsert, and approval execution pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.db import get_conn, get_setting, user_generated_dir, user_screenshot_dir, utc_now
from app.services.browser_filler import prepare_in_browser, submit_in_browser
from app.services.form_inspector import inspect_and_prefill_form
from app.services.latex_engine import compile_latex_to_pdf, tailor_latex_resume_full
from app.services.llm_client import generate_cover_letter


def get_active_resume(user_id: int = 1) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM resumes WHERE user_id = ? AND is_active = 1 ORDER BY id DESC LIMIT 1", (user_id,)
        ).fetchone()
        if not row:
            return {}
        return {
            "id": row["id"],
            "label": row["label"],
            "raw_tex": row["raw_tex"],
            "parsed": json.loads(row["parsed_json"]),
            "updated_at": row["updated_at"],
        }


def upsert_job(job: dict[str, Any], user_id: int = 1) -> tuple[int, bool]:
    """Insert or update job for a specific user. Returns (job_id, is_new)."""
    now = utc_now()
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id FROM jobs WHERE user_id = ? AND source = ? AND external_id = ?",
            (user_id, job["source"], job["external_id"]),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE jobs
                SET company = ?, title = ?, location = ?, remote_type = ?, salary = ?,
                    url = ?, apply_url = ?, ats_type = ?, ats_board = ?, ats_job_id = ?,
                    description = ?, tags_json = ?, match_score = ?, matched_skills_json = ?,
                    missing_skills_json = ?, match_reason = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    job["company"],
                    job["title"],
                    job["location"],
                    job["remote_type"],
                    job["salary"],
                    job["url"],
                    job["apply_url"],
                    job["ats_type"],
                    job.get("ats_board", ""),
                    job.get("ats_job_id", ""),
                    job["description"],
                    json.dumps(job.get("tags") or []),
                    job["match_score"],
                    json.dumps(job.get("matched_skills") or []),
                    json.dumps(job.get("missing_skills") or []),
                    job.get("match_reason", ""),
                    now,
                    existing["id"],
                    user_id,
                ),
            )
            return existing["id"], False

        cur = conn.execute(
            """
            INSERT INTO jobs (
                user_id, external_id, source, company, title, location, remote_type, salary,
                url, apply_url, ats_type, ats_board, ats_job_id, description, tags_json,
                match_score, matched_skills_json, missing_skills_json, match_reason,
                status, pipeline_stage, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'discovered', 'discovered', ?, ?)
            """,
            (
                user_id,
                job["external_id"],
                job["source"],
                job["company"],
                job["title"],
                job["location"],
                job["remote_type"],
                job["salary"],
                job["url"],
                job["apply_url"],
                job["ats_type"],
                job.get("ats_board", ""),
                job.get("ats_job_id", ""),
                job["description"],
                json.dumps(job.get("tags") or []),
                job["match_score"],
                json.dumps(job.get("matched_skills") or []),
                json.dumps(job.get("missing_skills") or []),
                job.get("match_reason", ""),
                now,
                now,
            ),
        )
        return cur.lastrowid, True


async def prepare_single_job(job_id: int, user_id: int = 1) -> dict[str, Any]:
    resume = get_active_resume(user_id=user_id)
    if not resume:
        raise ValueError("No active LaTeX resume.")
    profile = get_setting("profile", user_id=user_id)
    connections = get_setting("connections", user_id=user_id)

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
        if not row:
            raise KeyError("Job not found.")
        job = dict(row)

    matched = json.loads(job["matched_skills_json"])
    missing = json.loads(job["missing_skills_json"])

    tailor_res = tailor_latex_resume_full(
        raw_tex=resume["raw_tex"],
        parsed=resume["parsed"],
        job=job,
        matched_skills=matched,
        missing_skills=missing,
        connections=connections,
    )
    tailored_tex = tailor_res["tailored_tex"]
    changes_summary = list(tailor_res["changes_summary"])
    tailor_mode = tailor_res["mode"]

    gen_dir = user_generated_dir(user_id)
    shot_dir = user_screenshot_dir(user_id)
    stem = f"job_{job_id}_{job['company'][:18]}"
    compile_res = compile_latex_to_pdf(
        tailored_tex,
        gen_dir,
        stem,
        compiler_pref=connections.get("latex_compiler", "auto"),
        custom_path=connections.get("latex_custom_path", ""),
    )
    pdf_or_tex_path = compile_res.get("pdf_path") or compile_res.get("tex_path") or ""

    base_cover = "" if (connections.get("llm_provider") or "none").lower() != "none" else generate_cover_letter(
        connections, resume["parsed"], profile, job, matched
    )
    prefill = inspect_and_prefill_form(
        job, profile, resume["parsed"], base_cover, connections, matched_skills=matched
    )
    cover_letter = prefill["cover_letter"]
    recruiter_note = prefill["recruiter_note"]
    if prefill.get("used_ai"):
        tailor_mode = "ai"
        changes_summary.append(
            f"AI personalized cover letter, recruiter outreach note, and {len(prefill['form_fields'])} form answers for {job['company']}."
        )
    else:
        changes_summary.append(
            f"Generated tailored cover letter, recruiter outreach note, and pre-filled {len(prefill['form_fields'])} form fields."
        )

    screenshot_path = shot_dir / f"job_{job_id}_prefill.png"
    browser_logs = [
        f"Personalization mode: {tailor_mode}",
        f"Form inspection source: {prefill['inspection_source']}",
        f"LaTeX: {compile_res['message']}",
    ]
    job_status = "filled_pending_approval"
    app_status = "pending_approval"
    final_shot = ""

    if connections.get("auto_screenshot", True) and job.get("apply_url"):
        bres = await prepare_in_browser(
            apply_url=job["apply_url"],
            filled_fields=prefill["form_fields"],
            resume_file_path=pdf_or_tex_path,
            screenshot_path=screenshot_path,
            headless=(connections.get("browser_mode", "headless") != "visible"),
            use_persistent=bool(connections.get("use_persistent_browser", True)),
            user_id=user_id,
        )
        if bres.get("log"):
            browser_logs.append(bres["log"])
        if bres.get("screenshot_path"):
            final_shot = bres["screenshot_path"]
        if bres.get("needs_user_action"):
            job_status = "needs_user_action"
            app_status = "needs_user_action"

    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO applications (
                user_id, job_id, tailored_tex, tailored_pdf_path, cover_letter, recruiter_note,
                personalization_notes_json, tailor_mode,
                form_fields_json, filled_answers_json, screenshot_path,
                submission_log, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                tailored_tex = excluded.tailored_tex,
                tailored_pdf_path = excluded.tailored_pdf_path,
                cover_letter = excluded.cover_letter,
                recruiter_note = excluded.recruiter_note,
                personalization_notes_json = excluded.personalization_notes_json,
                tailor_mode = excluded.tailor_mode,
                form_fields_json = excluded.form_fields_json,
                filled_answers_json = excluded.filled_answers_json,
                screenshot_path = excluded.screenshot_path,
                submission_log = excluded.submission_log,
                status = excluded.status,
                updated_at = excluded.updated_at
            """,
            (
                user_id,
                job_id,
                tailored_tex,
                compile_res.get("pdf_path") or "",
                cover_letter,
                recruiter_note,
                json.dumps(changes_summary),
                tailor_mode,
                json.dumps(prefill["form_fields"]),
                json.dumps(prefill["filled_answers"]),
                final_shot,
                "\n".join(browser_logs),
                app_status,
                now,
                now,
            ),
        )
        conn.execute(
            "UPDATE jobs SET status = ?, pipeline_stage = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (job_status, job_status, now, job_id, user_id),
        )

    return {
        "job_id": job_id,
        "status": job_status,
        "app_status": app_status,
        "tailor_mode": tailor_mode,
        "match_score": job["match_score"],
    }


async def approve_and_submit_job(job_id: int, user_id: int = 1, actor: str = "User") -> dict[str, Any]:
    connections = get_setting("connections", user_id=user_id)
    with get_conn() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)).fetchone()
        app_row = conn.execute("SELECT * FROM applications WHERE job_id = ? AND user_id = ?", (job_id, user_id)).fetchone()
        if not job or not app_row:
            raise KeyError("Prepared application not found.")

    fields = json.loads(app_row["form_fields_json"])
    gen_dir = user_generated_dir(user_id)
    shot_dir = user_screenshot_dir(user_id)
    resume_file = app_row["tailored_pdf_path"] or str(gen_dir / f"job_{job_id}_tailored.tex")
    if not Path(resume_file).exists():
        Path(resume_file).write_text(app_row["tailored_tex"], encoding="utf-8")

    now = utc_now()
    shot_path = shot_dir / f"job_{job_id}_submitted.png"
    res = await submit_in_browser(
        apply_url=job["apply_url"],
        filled_fields=fields,
        resume_file_path=resume_file,
        screenshot_path=shot_path,
        headless=(connections.get("browser_mode", "headless") != "visible"),
        use_persistent=bool(connections.get("use_persistent_browser", True)),
        user_id=user_id,
    )

    if res.get("ok"):
        new_job_status = "submitted"
        new_app_status = "submitted"
        submitted_at = now
    elif res.get("needs_user_action"):
        new_job_status = "needs_user_action"
        new_app_status = "needs_user_action"
        submitted_at = ""
    else:
        new_job_status = "approved"
        new_app_status = "approved_manual_handoff"
        submitted_at = ""

    combined_log = (app_row["submission_log"] + "\n" + f"[{now}] {actor} approved. {res.get('log', '')}").strip()
    final_shot = res.get("screenshot_path") or app_row["screenshot_path"]

    with get_conn() as conn:
        conn.execute(
            """
            UPDATE applications
            SET status = ?, approved_at = ?, submitted_at = ?, screenshot_path = ?, submission_log = ?, updated_at = ?
            WHERE job_id = ? AND user_id = ?
            """,
            (new_app_status, now, submitted_at, final_shot, combined_log, now, job_id, user_id),
        )
        conn.execute(
            "UPDATE jobs SET status = ?, pipeline_stage = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (new_job_status, new_job_status, now, job_id, user_id),
        )

    return {
        "ok": True,
        "status": new_job_status,
        "app_status": new_app_status,
        "message": res.get("log", "Approved."),
        "manual_handoff": bool(res.get("manual_handoff")),
        "needs_user_action": bool(res.get("needs_user_action")),
    }
