"""FastAPI backend for AutoJobApply — Multi-user authenticated job automation platform."""

from __future__ import annotations

import hashlib
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.db import (
    ensure_dirs,
    get_conn,
    get_setting,
    init_db,
    save_setting,
    user_generated_dir,
    user_screenshot_dir,
    utc_now,
)
from app.services.auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_DAYS,
    delete_session,
    get_user_by_token,
    login_user,
    register_user,
)
from app.services.autopilot import (
    get_autopilot_state,
    run_autopilot_cycle,
    start_autopilot_loop,
    stop_autopilot_loop,
)
from app.services.browser_filler import launch_login_browser, playwright_status
from app.services.form_inspector import build_autofill_bookmarklet
from app.services.hf_sync import persistence_status, restore_data_from_hf, start_hf_sync_loop, stop_hf_sync_loop
from app.services.job_discovery import discover_jobs, import_job_from_url, score_job_against_resume
from app.services.latex_engine import (
    SAMPLE_LATEX_RESUME,
    compile_latex_to_pdf,
    compute_latex_diff,
    detect_latex_compiler,
    parse_latex_resume,
    render_resume_html,
)
from app.services.llm_client import test_llm_connection
from app.services.notifier import send_approval_notification
from app.services.pipeline import approve_and_submit_job, get_active_resume, prepare_single_job, upsert_job
from app.services.source_monitor import check_single_source, list_job_sources, monitor_all_sources
from app.services.vault import mask_secret, protect_secret, unprotect_secret, vault_backend_name

STATIC_DIR = Path(__file__).resolve().parent / "static"


class RegisterPayload(BaseModel):
    full_name: str
    email: str
    password: str


class LoginPayload(BaseModel):
    email: str
    password: str


class ResumePayload(BaseModel):
    label: str = "Primary Resume"
    raw_tex: str


class DiscoverPayload(BaseModel):
    query: str = "Software Engineer"
    max_per_source: int = Field(default=10, ge=1, le=30)


class ImportUrlPayload(BaseModel):
    url: str


class BatchPreparePayload(BaseModel):
    limit: int = Field(default=5, ge=1, le=20)
    min_score: float = Field(default=35.0, ge=0.0, le=100.0)


class ApplicationEditPayload(BaseModel):
    cover_letter: str | None = None
    recruiter_note: str | None = None
    tailored_tex: str | None = None
    filled_answers: dict[str, str] | None = None


class CredentialPayload(BaseModel):
    service_name: str
    category: str = "job_portal"
    username: str = ""
    secret: str = ""
    login_url: str = ""
    notes: str = ""


class StageUpdatePayload(BaseModel):
    pipeline_stage: str
    notes: str | None = None


class AutopilotRunPayload(BaseModel):
    query: str = ""


class BrowserLoginPayload(BaseModel):
    login_url: str = "https://www.linkedin.com/login"


class JobSourcePayload(BaseModel):
    name: str
    website_url: str
    category: str = "Custom Feed"
    adapter: str = "rss"
    feed_url: str = ""
    enabled: bool = True


class JobSourceTogglePayload(BaseModel):
    enabled: bool


def _extract_token(request: Request) -> str:
    cookie_tok = request.cookies.get(SESSION_COOKIE_NAME) or ""
    if cookie_tok:
        return cookie_tok
    auth_hdr = request.headers.get("Authorization") or ""
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return ""


def require_user(request: Request) -> dict[str, Any]:
    token = _extract_token(request)
    user = get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required. Please sign in.")
    return user


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        max_age=SESSION_TTL_DAYS * 86400,
        path="/",
    )


def _mask_connections(conn_data: dict[str, Any]) -> dict[str, Any]:
    out = dict(conn_data)
    for secret_field, flag_field in (("llm_api_key", "has_llm_api_key"), ("smtp_password", "has_smtp_password")):
        val = out.get(secret_field) or ""
        out[flag_field] = bool(val)
        out[secret_field] = mask_secret(val)
    return out


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_dirs()
    restore_data_from_hf()
    init_db()
    start_autopilot_loop()
    start_hf_sync_loop()
    try:
        yield
    finally:
        await stop_autopilot_loop()
        await stop_hf_sync_loop()


app = FastAPI(title="AutoJobApply", version="2.1.0", lifespan=lifespan)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html_file = STATIC_DIR / "index.html"
    return HTMLResponse(html_file.read_text(encoding="utf-8"))


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "auth_required": True,
        "playwright": playwright_status(),
        "latex_compiler": detect_latex_compiler("auto", ""),
        "vault_backend": vault_backend_name(),
        "persistence": persistence_status(),
    }


# ---------- Authentication Endpoints ----------
@app.post("/api/auth/register")
def api_register(payload: RegisterPayload, request: Request, response: Response) -> dict[str, Any]:
    try:
        user, token = register_user(payload.email, payload.password, payload.full_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _set_session_cookie(response, request, token)
    return {"ok": True, "user": user}


@app.post("/api/auth/login")
def api_login(payload: LoginPayload, request: Request, response: Response) -> dict[str, Any]:
    try:
        user, token = login_user(payload.email, payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    _set_session_cookie(response, request, token)
    return {"ok": True, "user": user}


@app.post("/api/auth/logout")
def api_logout(request: Request, response: Response) -> dict[str, Any]:
    token = _extract_token(request)
    delete_session(token)
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def api_me(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return {"user": user}


# ---------- Authenticated Per-User Artifacts ----------
@app.get("/api/artifacts/screenshots/{filename}")
def api_get_screenshot(filename: str, user: dict[str, Any] = Depends(require_user)) -> FileResponse:
    safe_name = Path(filename).name
    target = user_screenshot_dir(user["id"]) / safe_name
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Screenshot not found.")
    return FileResponse(str(target), media_type="image/png")


# ---------- Dashboard & Workspace ----------
@app.get("/api/dashboard")
def get_dashboard(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    resume = get_active_resume(user_id=uid)
    profile = get_setting("profile", user_id=uid)
    connections = _mask_connections(get_setting("connections", user_id=uid))
    compiler = detect_latex_compiler(connections.get("latex_compiler", "auto"), connections.get("latex_custom_path", ""))
    pw = playwright_status(uid)
    autopilot = get_autopilot_state(user_id=uid)

    with get_conn() as conn:
        job_rows = conn.execute(
            """
            SELECT j.*, a.status AS app_status, a.screenshot_path, a.tailored_pdf_path,
                   a.tailor_mode, a.personalization_notes_json,
                   a.approved_at, a.submitted_at, a.updated_at AS app_updated_at
            FROM jobs j
            LEFT JOIN applications a ON a.job_id = j.id AND a.user_id = j.user_id
            WHERE j.user_id = ?
            ORDER BY j.match_score DESC, j.id DESC
            """,
            (uid,),
        ).fetchall()
        creds_count = conn.execute("SELECT COUNT(*) AS c FROM credentials WHERE user_id = ?", (uid,)).fetchone()["c"]

    jobs = []
    counts = {
        "total": 0,
        "discovered": 0,
        "pending_approval": 0,
        "submitted": 0,
        "interviewing": 0,
        "offer": 0,
        "needs_user_action": 0,
        "rejected": 0,
    }
    for r in job_rows:
        counts["total"] += 1
        st = r["status"]
        stage = r["pipeline_stage"] or st
        if st == "discovered":
            counts["discovered"] += 1
        elif st in ("filled_pending_approval", "approved"):
            counts["pending_approval"] += 1
        elif st == "submitted":
            counts["submitted"] += 1
        elif st == "needs_user_action":
            counts["needs_user_action"] += 1
        elif st == "rejected":
            counts["rejected"] += 1
        if stage == "interviewing":
            counts["interviewing"] += 1
        elif stage == "offer":
            counts["offer"] += 1

        shot_url = ""
        if r["screenshot_path"] and Path(r["screenshot_path"]).exists():
            shot_url = f"/api/artifacts/screenshots/{Path(r['screenshot_path']).name}"

        jobs.append(
            {
                "id": r["id"],
                "source": r["source"],
                "company": r["company"],
                "title": r["title"],
                "location": r["location"],
                "remote_type": r["remote_type"],
                "salary": r["salary"],
                "url": r["url"],
                "apply_url": r["apply_url"],
                "ats_type": r["ats_type"],
                "description": r["description"][:420] + ("..." if len(r["description"]) > 420 else ""),
                "match_score": r["match_score"],
                "matched_skills": json.loads(r["matched_skills_json"]),
                "missing_skills": json.loads(r["missing_skills_json"]),
                "match_reason": r["match_reason"],
                "status": st,
                "pipeline_stage": stage,
                "notes": r["notes"] or "",
                "app_status": r["app_status"] or "",
                "tailor_mode": r["tailor_mode"] or "",
                "personalization_notes": json.loads(r["personalization_notes_json"] or "[]"),
                "has_pdf": bool(r["tailored_pdf_path"] and Path(r["tailored_pdf_path"]).exists()),
                "screenshot_url": shot_url,
                "submitted_at": r["submitted_at"] or "",
                "updated_at": r["updated_at"],
            }
        )

    return {
        "user": user,
        "resume": resume,
        "profile": profile,
        "connections": connections,
        "autopilot": autopilot,
        "sources": list_job_sources(user_id=uid),
        "capabilities": {
            "playwright": pw,
            "latex_compiler": compiler,
            "vault_backend": vault_backend_name(),
            "credentials_count": creds_count,
        },
        "counts": counts,
        "jobs": jobs,
    }


@app.get("/api/resume")
def get_resume(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return get_active_resume(user_id=user["id"])


@app.get("/api/resume/sample")
def get_sample_resume(user: dict[str, Any] = Depends(require_user)) -> dict[str, str]:
    return {"raw_tex": SAMPLE_LATEX_RESUME}


def _rescore_all_jobs(parsed: dict[str, Any], profile: dict[str, Any], user_id: int) -> None:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, title, description, tags_json, location, remote_type FROM jobs WHERE user_id = ?", (user_id,)
        ).fetchall()
        for r in rows:
            job_dict = {
                "title": r["title"],
                "description": r["description"],
                "tags": json.loads(r["tags_json"]),
                "location": r["location"],
                "remote_type": r["remote_type"],
            }
            scored = score_job_against_resume(job_dict, parsed, profile)
            conn.execute(
                """
                UPDATE jobs
                SET match_score = ?, matched_skills_json = ?, missing_skills_json = ?, match_reason = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    scored["match_score"],
                    json.dumps(scored["matched_skills"]),
                    json.dumps(scored["missing_skills"]),
                    scored["match_reason"],
                    utc_now(),
                    r["id"],
                    user_id,
                ),
            )


def _save_and_rescore_resume(label: str, raw_tex: str, user_id: int) -> dict[str, Any]:
    if not raw_tex.strip():
        raise HTTPException(status_code=400, detail="LaTeX content cannot be empty.")
    parsed = parse_latex_resume(raw_tex)
    now = utc_now()
    with get_conn() as conn:
        conn.execute("UPDATE resumes SET is_active = 0 WHERE user_id = ?", (user_id,))
        cur = conn.execute(
            "INSERT INTO resumes (user_id, label, raw_tex, parsed_json, is_active, created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
            (user_id, label or "My LaTeX Resume", raw_tex, json.dumps(parsed), now, now),
        )
        resume_id = cur.lastrowid

    profile = get_setting("profile", user_id=user_id)
    for field in ("full_name", "email", "phone", "location", "linkedin_url", "github_url", "portfolio_url"):
        if parsed.get(field) and (
            not profile.get(field)
            or profile.get(field) == "alex.rivera@example.com"
            or profile.get("full_name") == "Alex Rivera"
        ):
            profile[field] = parsed[field]
    save_setting("profile", profile, user_id=user_id)
    _rescore_all_jobs(parsed, profile, user_id=user_id)
    return {"id": resume_id, "label": label, "raw_tex": raw_tex, "parsed": parsed, "updated_at": now}


@app.post("/api/resume")
def save_resume(payload: ResumePayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return _save_and_rescore_resume(payload.label, payload.raw_tex, user_id=user["id"])


@app.post("/api/resume/upload")
async def upload_resume(file: UploadFile = File(...), user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    raw_bytes = await file.read()
    raw_tex = raw_bytes.decode("utf-8", errors="replace")
    return _save_and_rescore_resume(file.filename or "Uploaded Resume.tex", raw_tex, user_id=user["id"])


@app.get("/api/resume/print", response_class=HTMLResponse)
def print_active_resume(user: dict[str, Any] = Depends(require_user)) -> HTMLResponse:
    resume = get_active_resume(user_id=user["id"])
    if not resume:
        raise HTTPException(status_code=404, detail="No active resume found.")
    return HTMLResponse(render_resume_html(resume["parsed"]))


@app.get("/api/resume/pdf")
def pdf_active_resume(user: dict[str, Any] = Depends(require_user)) -> FileResponse:
    uid = user["id"]
    resume = get_active_resume(user_id=uid)
    if not resume or not resume.get("raw_tex"):
        raise HTTPException(status_code=404, detail="No active resume found.")
    raw_tex = resume["raw_tex"]
    tex_hash = hashlib.sha256(raw_tex.encode("utf-8")).hexdigest()[:12]
    stem = f"master_{tex_hash}"
    out_dir = user_generated_dir(uid)
    cached_pdf = out_dir / f"{stem}.pdf"
    if cached_pdf.is_file():
        return FileResponse(
            cached_pdf,
            media_type="application/pdf",
            headers={"Content-Disposition": 'inline; filename="resume.pdf"'},
        )
    conn_cfg = get_setting("connections", user_id=uid)
    res = compile_latex_to_pdf(
        tex_content=raw_tex,
        output_dir=out_dir,
        filename_stem=stem,
        compiler_pref=conn_cfg.get("latex_compiler", "auto"),
        custom_path=conn_cfg.get("latex_custom_path", ""),
    )
    if not res.get("ok") or not res.get("pdf_path"):
        raise HTTPException(status_code=503, detail=res.get("message") or "LaTeX PDF compilation failed.")
    return FileResponse(
        res["pdf_path"],
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="resume.pdf"'},
    )


@app.get("/api/profile")
def api_get_profile(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return get_setting("profile", user_id=user["id"])


@app.put("/api/profile")
def api_save_profile(payload: dict[str, Any], user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    current = get_setting("profile", user_id=uid)
    current.update(payload)
    saved = save_setting("profile", current, user_id=uid)
    resume = get_active_resume(user_id=uid)
    if resume:
        _rescore_all_jobs(resume["parsed"], saved, user_id=uid)
    return saved


@app.get("/api/connections")
def api_get_connections(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return _mask_connections(get_setting("connections", user_id=user["id"]))


@app.put("/api/connections")
def api_save_connections(payload: dict[str, Any], user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    current = get_setting("connections", user_id=uid)
    for secret_key in ("llm_api_key", "smtp_password"):
        incoming = payload.get(secret_key)
        if isinstance(incoming, str) and "••••" in incoming:
            payload[secret_key] = current.get(secret_key, "")
    current.update(payload)
    saved = save_setting("connections", current, user_id=uid)
    return _mask_connections(saved)


@app.post("/api/connections/test-llm")
def api_test_llm(payload: dict[str, Any] | None = None, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    current = get_setting("connections", user_id=user["id"])
    if payload:
        test_cfg = dict(current)
        test_cfg.update(payload)
        if isinstance(test_cfg.get("llm_api_key"), str) and "••••" in test_cfg["llm_api_key"]:
            test_cfg["llm_api_key"] = current.get("llm_api_key", "")
    else:
        test_cfg = current
    return test_llm_connection(test_cfg)


@app.post("/api/connections/test-latex")
def api_test_latex(payload: dict[str, Any] | None = None, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    conn_cfg = get_setting("connections", user_id=user["id"])
    pref = (payload or {}).get("latex_compiler", conn_cfg.get("latex_compiler", "auto"))
    custom = (payload or {}).get("latex_custom_path", conn_cfg.get("latex_custom_path", ""))
    found = detect_latex_compiler(pref, custom)
    if found:
        return {"ok": True, "compiler": found, "message": f"LaTeX compiler ready: {found}"}
    return {
        "ok": False,
        "compiler": None,
        "message": "No local LaTeX binary found (pdflatex/xelatex/tectonic). Built-in Print/Save-PDF preview is ready.",
    }


@app.post("/api/connections/test-smtp")
def api_test_smtp(payload: dict[str, Any] | None = None, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    current = get_setting("connections", user_id=user["id"])
    cfg = dict(current)
    if payload:
        cfg.update(payload)
        if isinstance(cfg.get("smtp_password"), str) and "••••" in cfg["smtp_password"]:
            cfg["smtp_password"] = current.get("smtp_password", "")
    cfg["smtp_enabled"] = True
    return send_approval_notification(
        cfg,
        subject="AutoJobApply: Test Notification",
        body="Your AutoJobApply SMTP alert connection is working.",
    )


# ---------- Encrypted Credentials Vault ----------
@app.get("/api/credentials")
def api_list_credentials(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM credentials WHERE user_id = ? ORDER BY service_name ASC", (user["id"],)
        ).fetchall()
    items = []
    for r in rows:
        plain = unprotect_secret(r["encrypted_secret"])
        items.append(
            {
                "id": r["id"],
                "service_name": r["service_name"],
                "category": r["category"],
                "username": r["username"],
                "masked_secret": mask_secret(plain),
                "has_secret": bool(plain),
                "login_url": r["login_url"],
                "notes": r["notes"],
                "updated_at": r["updated_at"],
            }
        )
    return {"vault_backend": vault_backend_name(), "items": items}


@app.post("/api/credentials")
def api_save_credential(payload: CredentialPayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    name = payload.service_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Service name is required.")
    now = utc_now()
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id, encrypted_secret FROM credentials WHERE user_id = ? AND service_name = ?", (uid, name)
        ).fetchone()
        if existing and ("••••" in payload.secret or not payload.secret):
            enc_secret = existing["encrypted_secret"]
        else:
            enc_secret = protect_secret(payload.secret)
        conn.execute(
            """
            INSERT INTO credentials (user_id, service_name, category, username, encrypted_secret, login_url, notes, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, service_name) DO UPDATE SET
                category = excluded.category,
                username = excluded.username,
                encrypted_secret = excluded.encrypted_secret,
                login_url = excluded.login_url,
                notes = excluded.notes,
                updated_at = excluded.updated_at
            """,
            (uid, name, payload.category, payload.username.strip(), enc_secret, payload.login_url.strip(), payload.notes.strip(), now),
        )
    return {"ok": True}


@app.delete("/api/credentials/{cred_id}")
def api_delete_credential(cred_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    with get_conn() as conn:
        conn.execute("DELETE FROM credentials WHERE id = ? AND user_id = ?", (cred_id, user["id"]))
    return {"ok": True}


@app.post("/api/browser/login-session")
async def api_launch_login_browser(payload: BrowserLoginPayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return await launch_login_browser(payload.login_url.strip() or "https://www.linkedin.com/login", user_id=user["id"])


# ---------- Discovery, Preparation & Approval ----------
@app.post("/api/jobs/discover")
async def api_discover_jobs(payload: DiscoverPayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    resume = get_active_resume(user_id=uid)
    if not resume:
        raise HTTPException(status_code=400, detail="Please save a LaTeX resume first.")
    profile = get_setting("profile", user_id=uid)
    connections = get_setting("connections", user_id=uid)

    result = await discover_jobs(
        query=payload.query.strip(),
        connections=connections,
        parsed_resume=resume["parsed"],
        profile=profile,
        max_per_source=payload.max_per_source,
        user_id=uid,
    )
    saved_ids = [upsert_job(job, user_id=uid)[0] for job in result["jobs"]]
    return {
        "discovered_count": len(saved_ids),
        "source_stats": result["source_stats"],
    }


@app.post("/api/jobs/import-url")
def api_import_job_url(payload: ImportUrlPayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    url = payload.url.strip()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Enter a valid http:// or https:// job URL.")
    resume = get_active_resume(user_id=uid)
    profile = get_setting("profile", user_id=uid)
    try:
        job = import_job_from_url(url)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not fetch URL: {exc}")

    scored = score_job_against_resume(job, resume.get("parsed", {}), profile)
    job.update(scored)
    job_id, _is_new = upsert_job(job, user_id=uid)
    return {"job_id": job_id, "job": job}


@app.post("/api/jobs/{job_id}/prepare")
async def api_prepare_job(job_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    try:
        return await prepare_single_job(job_id, user_id=user["id"])
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/jobs/batch-prepare")
async def api_batch_prepare(payload: BatchPreparePayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id FROM jobs
            WHERE user_id = ? AND status = 'discovered' AND match_score >= ?
            ORDER BY match_score DESC
            LIMIT ?
            """,
            (uid, payload.min_score, payload.limit),
        ).fetchall()

    prepared = []
    for r in rows:
        res = await prepare_single_job(r["id"], user_id=uid)
        prepared.append(res)
    return {"prepared_count": len(prepared), "items": prepared}


@app.patch("/api/jobs/{job_id}/stage")
def api_update_job_stage(job_id: int, payload: StageUpdatePayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    allowed = {"discovered", "filled_pending_approval", "approved", "submitted", "interviewing", "offer", "rejected", "needs_user_action"}
    if payload.pipeline_stage not in allowed:
        raise HTTPException(status_code=400, detail="Invalid pipeline stage.")
    now = utc_now()
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM jobs WHERE id = ? AND user_id = ?", (job_id, uid)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        if payload.notes is not None:
            conn.execute(
                "UPDATE jobs SET pipeline_stage = ?, notes = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (payload.pipeline_stage, payload.notes, now, job_id, uid),
            )
        else:
            conn.execute(
                "UPDATE jobs SET pipeline_stage = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (payload.pipeline_stage, now, job_id, uid),
            )
    return {"ok": True}


@app.get("/api/applications/{job_id}")
def api_get_application(job_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    resume = get_active_resume(user_id=uid)
    profile = get_setting("profile", user_id=uid)
    with get_conn() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE id = ? AND user_id = ?", (job_id, uid)).fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found.")
        app_row = conn.execute("SELECT * FROM applications WHERE job_id = ? AND user_id = ?", (job_id, uid)).fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Application has not been prepared yet.")

    shot_url = ""
    if app_row["screenshot_path"] and Path(app_row["screenshot_path"]).exists():
        shot_url = f"/api/artifacts/screenshots/{Path(app_row['screenshot_path']).name}"

    filled_answers = json.loads(app_row["filled_answers_json"])
    latex_diff = compute_latex_diff(resume.get("raw_tex", ""), app_row["tailored_tex"])
    bookmarklet = build_autofill_bookmarklet(filled_answers, profile)

    return {
        "job": {
            "id": job["id"],
            "company": job["company"],
            "title": job["title"],
            "location": job["location"],
            "remote_type": job["remote_type"],
            "salary": job["salary"],
            "url": job["url"],
            "apply_url": job["apply_url"],
            "ats_type": job["ats_type"],
            "description": job["description"],
            "match_score": job["match_score"],
            "matched_skills": json.loads(job["matched_skills_json"]),
            "missing_skills": json.loads(job["missing_skills_json"]),
            "match_reason": job["match_reason"],
            "status": job["status"],
            "pipeline_stage": job["pipeline_stage"] or job["status"],
            "notes": job["notes"] or "",
        },
        "application": {
            "id": app_row["id"],
            "tailored_tex": app_row["tailored_tex"],
            "latex_diff": latex_diff,
            "has_pdf": bool(app_row["tailored_pdf_path"] and Path(app_row["tailored_pdf_path"]).exists()),
            "cover_letter": app_row["cover_letter"],
            "recruiter_note": app_row["recruiter_note"] or "",
            "personalization_notes": json.loads(app_row["personalization_notes_json"] or "[]"),
            "tailor_mode": app_row["tailor_mode"] or "rule-based",
            "form_fields": json.loads(app_row["form_fields_json"]),
            "filled_answers": filled_answers,
            "bookmarklet": bookmarklet,
            "screenshot_url": shot_url,
            "submission_log": app_row["submission_log"],
            "status": app_row["status"],
            "approved_at": app_row["approved_at"],
            "submitted_at": app_row["submitted_at"],
        },
    }


@app.put("/api/applications/{job_id}")
def api_update_application(job_id: int, payload: ApplicationEditPayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    with get_conn() as conn:
        app_row = conn.execute("SELECT * FROM applications WHERE job_id = ? AND user_id = ?", (job_id, uid)).fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Prepared application not found.")
        fields = json.loads(app_row["form_fields_json"])
        answers = json.loads(app_row["filled_answers_json"])
        if payload.filled_answers is not None:
            answers.update(payload.filled_answers)
            for f in fields:
                if f["name"] in answers:
                    f["value"] = answers[f["name"]]

        new_cl = payload.cover_letter if payload.cover_letter is not None else app_row["cover_letter"]
        new_rn = payload.recruiter_note if payload.recruiter_note is not None else (app_row["recruiter_note"] or "")
        new_tex = payload.tailored_tex if payload.tailored_tex is not None else app_row["tailored_tex"]

        conn.execute(
            """
            UPDATE applications
            SET cover_letter = ?, recruiter_note = ?, tailored_tex = ?, form_fields_json = ?, filled_answers_json = ?, updated_at = ?
            WHERE job_id = ? AND user_id = ?
            """,
            (new_cl, new_rn, new_tex, json.dumps(fields), json.dumps(answers), utc_now(), job_id, uid),
        )
    return {"ok": True}


@app.post("/api/applications/{job_id}/retailor")
async def api_retailor_application(job_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    try:
        return await prepare_single_job(job_id, user_id=user["id"])
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/applications/{job_id}/approve")
async def api_approve_application(job_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    try:
        return await approve_and_submit_job(job_id, user_id=user["id"], actor=user["full_name"])
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/applications/{job_id}/mark-submitted")
def api_mark_submitted(job_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            "UPDATE jobs SET status = 'submitted', pipeline_stage = 'submitted', updated_at = ? WHERE id = ? AND user_id = ?",
            (now, job_id, uid),
        )
        conn.execute(
            "UPDATE applications SET status = 'submitted', submitted_at = ?, submission_log = submission_log || ?, updated_at = ? WHERE job_id = ? AND user_id = ?",
            (now, f"\n[{now}] Marked submitted by user.", now, job_id, uid),
        )
    return {"ok": True}


@app.post("/api/applications/{job_id}/reject")
def api_reject_application(job_id: int, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    now = utc_now()
    with get_conn() as conn:
        conn.execute(
            "UPDATE jobs SET status = 'rejected', pipeline_stage = 'rejected', updated_at = ? WHERE id = ? AND user_id = ?",
            (now, job_id, uid),
        )
        conn.execute(
            "UPDATE applications SET status = 'rejected', updated_at = ? WHERE job_id = ? AND user_id = ?",
            (now, job_id, uid),
        )
    return {"ok": True}


@app.get("/api/applications/{job_id}/download-tex")
def api_download_tex(job_id: int, user: dict[str, Any] = Depends(require_user)) -> PlainTextResponse:
    with get_conn() as conn:
        app_row = conn.execute(
            "SELECT tailored_tex FROM applications WHERE job_id = ? AND user_id = ?", (job_id, user["id"])
        ).fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Not found.")
    return PlainTextResponse(
        app_row["tailored_tex"],
        headers={"Content-Disposition": f'attachment; filename="resume_job_{job_id}.tex"'},
    )


@app.get("/api/applications/{job_id}/download-pdf")
def api_download_pdf(job_id: int, user: dict[str, Any] = Depends(require_user)) -> FileResponse:
    with get_conn() as conn:
        app_row = conn.execute(
            "SELECT tailored_pdf_path FROM applications WHERE job_id = ? AND user_id = ?", (job_id, user["id"])
        ).fetchone()
        if not app_row or not app_row["tailored_pdf_path"] or not Path(app_row["tailored_pdf_path"]).exists():
            raise HTTPException(status_code=404, detail="Compiled PDF not available for this job.")
    return FileResponse(app_row["tailored_pdf_path"], media_type="application/pdf", filename=f"resume_job_{job_id}.pdf")


@app.get("/api/applications/{job_id}/print-resume", response_class=HTMLResponse)
def api_print_tailored_resume(job_id: int, user: dict[str, Any] = Depends(require_user)) -> HTMLResponse:
    uid = user["id"]
    with get_conn() as conn:
        job = conn.execute("SELECT title, company FROM jobs WHERE id = ? AND user_id = ?", (job_id, uid)).fetchone()
        app_row = conn.execute("SELECT tailored_tex FROM applications WHERE job_id = ? AND user_id = ?", (job_id, uid)).fetchone()
        if not job or not app_row:
            raise HTTPException(status_code=404, detail="Not found.")
    parsed = parse_latex_resume(app_row["tailored_tex"])
    return HTMLResponse(render_resume_html(parsed, job_title=job["title"], company=job["company"]))


# ---------- Auto-Pilot Scheduler Endpoints ----------
@app.get("/api/autopilot")
def api_get_autopilot(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return get_autopilot_state(user_id=user["id"])


@app.post("/api/autopilot/run")
async def api_run_autopilot(payload: AutopilotRunPayload | None = None, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    query = payload.query if payload else ""
    return await run_autopilot_cycle(trigger="manual", custom_query=query, user_id=user["id"])


# ---------- Monitored Job Platforms Directory ----------
@app.get("/api/sources")
def api_list_sources(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return list_job_sources(user_id=user["id"])


@app.post("/api/sources")
def api_add_source(payload: JobSourcePayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    clean_key = re.sub(r"[^a-z0-9]+", "_", payload.name.lower()).strip("_") or "custom_site"
    now = utc_now()
    cfg = {"feed_url": payload.feed_url.strip()} if payload.feed_url.strip() else {}
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO job_sources (
                user_id, source_key, name, website_url, category, adapter, config_json, enabled, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, source_key) DO UPDATE SET
                name = excluded.name,
                website_url = excluded.website_url,
                category = excluded.category,
                adapter = excluded.adapter,
                config_json = excluded.config_json,
                enabled = excluded.enabled,
                updated_at = excluded.updated_at
            """,
            (
                uid,
                clean_key,
                payload.name.strip(),
                payload.website_url.strip(),
                payload.category.strip(),
                payload.adapter.strip(),
                json.dumps(cfg),
                1 if payload.enabled else 0,
                now,
                now,
            ),
        )
    return {"ok": True, "source_key": clean_key}


@app.patch("/api/sources/{source_key}")
def api_toggle_source(source_key: str, payload: JobSourceTogglePayload, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE job_sources SET enabled = ?, updated_at = ? WHERE user_id = ? AND source_key = ?",
            (1 if payload.enabled else 0, utc_now(), user["id"], source_key),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Source not found.")
    return {"ok": True}


@app.delete("/api/sources/{source_key}")
def api_delete_source(source_key: str, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    with get_conn() as conn:
        conn.execute("DELETE FROM job_sources WHERE user_id = ? AND source_key = ?", (user["id"], source_key))
    return {"ok": True}


@app.post("/api/sources/monitor")
async def api_monitor_all_sources(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    return await monitor_all_sources(only_enabled=False, user_id=user["id"])


@app.post("/api/sources/{source_key}/check")
async def api_check_single_source(source_key: str, user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    uid = user["id"]
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM job_sources WHERE user_id = ? AND source_key = ?", (uid, source_key)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Source not found.")
        src = dict(row)
    src["config"] = json.loads(src.pop("config_json") or "{}")
    return await check_single_source(src, user_id=uid)
