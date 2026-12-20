"""SQLite persistence layer for AutoJobApply (multi-user isolated)."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.services.vault import protect_secret, unprotect_secret

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
SCREENSHOT_DIR = DATA_DIR / "screenshots"
GENERATED_DIR = DATA_DIR / "generated"
BROWSER_PROFILE_DIR = DATA_DIR / "browser_profile"
DB_PATH = DATA_DIR / "autojobapply.db"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)


def user_screenshot_dir(user_id: int) -> Path:
    d = SCREENSHOT_DIR / f"user_{user_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def user_generated_dir(user_id: int) -> Path:
    d = GENERATED_DIR / f"user_{user_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def user_browser_profile_dir(user_id: int) -> Path:
    d = BROWSER_PROFILE_DIR / f"user_{user_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    ensure_dirs()
    path = db_path or DB_PATH
    conn = sqlite3.connect(str(path), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


DEFAULT_PROFILE: dict[str, Any] = {
    "full_name": "",
    "email": "",
    "phone": "",
    "location": "Remote / United States",
    "linkedin_url": "",
    "github_url": "",
    "portfolio_url": "",
    "work_authorization": "Authorized to work without sponsorship",
    "requires_sponsorship": "No",
    "salary_expectation": "",
    "notice_period": "2 weeks",
    "years_experience": "3",
    "target_roles": "Software Engineer, Backend Engineer, Full Stack Engineer, AI Engineer",
    "preferred_locations": "Remote, San Francisco, New York, Bangalore, London",
    "remote_only": False,
    "excluded_keywords": "unpaid, internship",
    "gender_eeo": "Decline to self-identify",
    "veteran_eeo": "I am not a protected veteran",
    "disability_eeo": "I do not wish to answer",
    "custom_qa": {
        "why_company": "I enjoy building reliable, high-impact software systems and my hands-on experience aligns closely with your stack and product goals.",
        "relocation": "Open to remote or discussing relocation for the right role.",
        "start_date": "Available within 2 weeks of offer acceptance.",
    },
}

DEFAULT_CONNECTIONS: dict[str, Any] = {
    "llm_provider": "none",
    "llm_model": "gpt-4o-mini",
    "llm_api_key": "",
    "llm_base_url": "",
    "enabled_sources": [
        "remotive",
        "himalayas",
        "remoteok",
        "arbeitnow",
        "jobicy",
        "themuse",
        "hn_jobs",
        "weworkremotely",
        "hiring_cafe",
        "greenhouse",
        "lever",
        "ashby",
        "smartrecruiters",
        "workable",
    ],
    "greenhouse_boards": ["stripe", "vercel", "anthropic", "figma", "databricks"],
    "lever_boards": ["netflix", "palantir", "mistral"],
    "ashby_boards": ["openai", "linear", "ramp", "perplexity"],
    "smartrecruiters_boards": ["Visa", "Bosch"],
    "workable_boards": [],
    "custom_feeds": [],
    "latex_compiler": "auto",
    "latex_custom_path": "",
    "browser_mode": "headless",
    "use_persistent_browser": True,
    "auto_screenshot": True,
    "min_match_score": 40,
    "autopilot_enabled": False,
    "autopilot_interval_minutes": 60,
    "autopilot_max_prepare": 5,
    "autopilot_auto_submit": False,
    "autopilot_auto_submit_threshold": 92,
    "smtp_enabled": False,
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 587,
    "smtp_username": "",
    "smtp_password": "",
    "notify_email": "",
}

DEFAULT_JOB_SOURCES: list[dict[str, Any]] = [
    {"source_key": "remotive", "name": "Remotive", "website_url": "https://remotive.com", "category": "Remote Tech Board", "adapter": "remotive", "enabled": 1},
    {"source_key": "himalayas", "name": "Himalayas", "website_url": "https://himalayas.app/jobs", "category": "Remote Tech Board", "adapter": "himalayas", "enabled": 1},
    {"source_key": "remoteok", "name": "RemoteOK", "website_url": "https://remoteok.com", "category": "Remote Tech Board", "adapter": "remoteok", "enabled": 1},
    {"source_key": "arbeitnow", "name": "Arbeitnow", "website_url": "https://www.arbeitnow.com", "category": "EU & Remote Tech", "adapter": "arbeitnow", "enabled": 1},
    {"source_key": "jobicy", "name": "Jobicy", "website_url": "https://jobicy.com", "category": "Remote Aggregator", "adapter": "jobicy", "enabled": 1},
    {"source_key": "themuse", "name": "The Muse", "website_url": "https://www.themuse.com/jobs", "category": "Company & Tech Roles", "adapter": "themuse", "enabled": 1},
    {"source_key": "hn_jobs", "name": "Hacker News Jobs", "website_url": "https://news.ycombinator.com/jobs", "category": "YC Startups", "adapter": "hn_jobs", "enabled": 1},
    {"source_key": "weworkremotely", "name": "WeWorkRemotely", "website_url": "https://weworkremotely.com", "category": "Remote RSS Feed", "adapter": "weworkremotely", "enabled": 1},
    {"source_key": "hiring_cafe", "name": "Hiring.cafe", "website_url": "https://hiring.cafe", "category": "AI Job Aggregator (MCP / Browser)", "adapter": "hiring_cafe", "enabled": 1},
    {"source_key": "greenhouse", "name": "Greenhouse ATS Boards", "website_url": "https://boards.greenhouse.io", "category": "Direct Company ATS", "adapter": "greenhouse", "enabled": 1},
    {"source_key": "lever", "name": "Lever ATS Boards", "website_url": "https://jobs.lever.co", "category": "Direct Company ATS", "adapter": "lever", "enabled": 1},
    {"source_key": "ashby", "name": "Ashby ATS Boards", "website_url": "https://jobs.ashbyhq.com", "category": "Direct Company ATS", "adapter": "ashby", "enabled": 1},
    {"source_key": "smartrecruiters", "name": "SmartRecruiters ATS", "website_url": "https://www.smartrecruiters.com", "category": "Direct Company ATS", "adapter": "smartrecruiters", "enabled": 1},
    {"source_key": "workable", "name": "Workable ATS Boards", "website_url": "https://apply.workable.com", "category": "Direct Company ATS", "adapter": "workable", "enabled": 0},
    {"source_key": "linkedin_portal", "name": "LinkedIn Jobs (Browser Portal)", "website_url": "https://www.linkedin.com/jobs", "category": "Authenticated Browser Portal", "adapter": "playwright_portal", "enabled": 0},
    {"source_key": "wellfound_portal", "name": "Wellfound (Browser Portal)", "website_url": "https://wellfound.com/jobs", "category": "Authenticated Browser Portal", "adapter": "playwright_portal", "enabled": 0},
]


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    return any(r["name"] == column for r in conn.execute(f"PRAGMA table_info({table})").fetchall())


def init_db(db_path: Path | None = None) -> None:
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS resumes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                label TEXT NOT NULL,
                raw_tex TEXT NOT NULL,
                parsed_json TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_settings (
                user_id INTEGER NOT NULL,
                key TEXT NOT NULL,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, key)
            );

            CREATE TABLE IF NOT EXISTS credentials (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                service_name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'job_portal',
                username TEXT NOT NULL DEFAULT '',
                encrypted_secret TEXT NOT NULL DEFAULT '',
                login_url TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, service_name)
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                external_id TEXT NOT NULL,
                source TEXT NOT NULL,
                company TEXT NOT NULL,
                title TEXT NOT NULL,
                location TEXT NOT NULL,
                remote_type TEXT NOT NULL,
                salary TEXT NOT NULL,
                url TEXT NOT NULL,
                apply_url TEXT NOT NULL,
                ats_type TEXT NOT NULL,
                ats_board TEXT NOT NULL DEFAULT '',
                ats_job_id TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL,
                tags_json TEXT NOT NULL DEFAULT '[]',
                match_score REAL NOT NULL DEFAULT 0,
                matched_skills_json TEXT NOT NULL DEFAULT '[]',
                missing_skills_json TEXT NOT NULL DEFAULT '[]',
                match_reason TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'discovered',
                pipeline_stage TEXT NOT NULL DEFAULT 'discovered',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, source, external_id)
            );

            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                job_id INTEGER NOT NULL UNIQUE,
                tailored_tex TEXT NOT NULL,
                tailored_pdf_path TEXT NOT NULL DEFAULT '',
                cover_letter TEXT NOT NULL DEFAULT '',
                recruiter_note TEXT NOT NULL DEFAULT '',
                personalization_notes_json TEXT NOT NULL DEFAULT '[]',
                tailor_mode TEXT NOT NULL DEFAULT 'rule-based',
                form_fields_json TEXT NOT NULL DEFAULT '[]',
                filled_answers_json TEXT NOT NULL DEFAULT '{}',
                screenshot_path TEXT NOT NULL DEFAULT '',
                submission_log TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending_approval',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                approved_at TEXT NOT NULL DEFAULT '',
                submitted_at TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS autopilot_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                trigger TEXT NOT NULL,
                query TEXT NOT NULL,
                discovered_count INTEGER NOT NULL DEFAULT 0,
                prepared_count INTEGER NOT NULL DEFAULT 0,
                submitted_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'completed',
                summary TEXT NOT NULL DEFAULT '',
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS job_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                source_key TEXT NOT NULL,
                name TEXT NOT NULL,
                website_url TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Custom Feed',
                adapter TEXT NOT NULL DEFAULT 'rss',
                config_json TEXT NOT NULL DEFAULT '{}',
                enabled INTEGER NOT NULL DEFAULT 1,
                last_status TEXT NOT NULL DEFAULT 'untested',
                last_latency_ms INTEGER NOT NULL DEFAULT 0,
                last_jobs_found INTEGER NOT NULL DEFAULT 0,
                total_jobs_pulled INTEGER NOT NULL DEFAULT 0,
                consecutive_failures INTEGER NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT '',
                last_checked_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, source_key)
            );

            CREATE TABLE IF NOT EXISTS source_check_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL DEFAULT 1,
                source_key TEXT NOT NULL,
                status TEXT NOT NULL,
                latency_ms INTEGER NOT NULL DEFAULT 0,
                jobs_found INTEGER NOT NULL DEFAULT 0,
                error_message TEXT NOT NULL DEFAULT '',
                checked_at TEXT NOT NULL
            );
            """
        )

        # Upgrade any pre-multi-tenant DB tables cleanly
        for tbl in ("resumes", "applications", "autopilot_runs", "source_check_logs"):
            if not _has_column(conn, tbl, "user_id"):
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN user_id INTEGER NOT NULL DEFAULT 1")

        # Rebuild tables whose UNIQUE constraints need user_id scoping if upgraded from v1/v2
        if not _has_column(conn, "credentials", "user_id"):
            conn.executescript(
                """
                ALTER TABLE credentials RENAME TO _credentials_old;
                CREATE TABLE credentials (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL DEFAULT 1,
                    service_name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'job_portal',
                    username TEXT NOT NULL DEFAULT '',
                    encrypted_secret TEXT NOT NULL DEFAULT '',
                    login_url TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    UNIQUE(user_id, service_name)
                );
                INSERT INTO credentials (id, user_id, service_name, category, username, encrypted_secret, login_url, notes, updated_at)
                SELECT id, 1, service_name, category, username, encrypted_secret, login_url, notes, updated_at FROM _credentials_old;
                DROP TABLE _credentials_old;
                """
            )
        if not _has_column(conn, "jobs", "user_id"):
            conn.executescript(
                """
                PRAGMA foreign_keys=OFF;
                ALTER TABLE jobs RENAME TO _jobs_old;
                CREATE TABLE jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL DEFAULT 1,
                    external_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    company TEXT NOT NULL,
                    title TEXT NOT NULL,
                    location TEXT NOT NULL,
                    remote_type TEXT NOT NULL,
                    salary TEXT NOT NULL,
                    url TEXT NOT NULL,
                    apply_url TEXT NOT NULL,
                    ats_type TEXT NOT NULL,
                    ats_board TEXT NOT NULL DEFAULT '',
                    ats_job_id TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    match_score REAL NOT NULL DEFAULT 0,
                    matched_skills_json TEXT NOT NULL DEFAULT '[]',
                    missing_skills_json TEXT NOT NULL DEFAULT '[]',
                    match_reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'discovered',
                    pipeline_stage TEXT NOT NULL DEFAULT 'discovered',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(user_id, source, external_id)
                );
                INSERT INTO jobs (
                    id, user_id, external_id, source, company, title, location, remote_type, salary,
                    url, apply_url, ats_type, ats_board, ats_job_id, description, tags_json,
                    match_score, matched_skills_json, missing_skills_json, match_reason,
                    status, pipeline_stage, notes, created_at, updated_at
                )
                SELECT
                    id, 1, external_id, source, company, title, location, remote_type, salary,
                    url, apply_url, ats_type, ats_board, ats_job_id, description, tags_json,
                    match_score, matched_skills_json, missing_skills_json, match_reason,
                    status, COALESCE(pipeline_stage, status), COALESCE(notes, ''), created_at, updated_at
                FROM _jobs_old;
                DROP TABLE _jobs_old;
                PRAGMA foreign_keys=ON;
                """
            )
        if not _has_column(conn, "job_sources", "user_id"):
            conn.executescript(
                """
                ALTER TABLE job_sources RENAME TO _job_sources_old;
                CREATE TABLE job_sources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL DEFAULT 1,
                    source_key TEXT NOT NULL,
                    name TEXT NOT NULL,
                    website_url TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'Custom Feed',
                    adapter TEXT NOT NULL DEFAULT 'rss',
                    config_json TEXT NOT NULL DEFAULT '{}',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_status TEXT NOT NULL DEFAULT 'untested',
                    last_latency_ms INTEGER NOT NULL DEFAULT 0,
                    last_jobs_found INTEGER NOT NULL DEFAULT 0,
                    total_jobs_pulled INTEGER NOT NULL DEFAULT 0,
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    last_checked_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(user_id, source_key)
                );
                INSERT INTO job_sources (
                    id, user_id, source_key, name, website_url, category, adapter, config_json, enabled,
                    last_status, last_latency_ms, last_jobs_found, total_jobs_pulled, consecutive_failures,
                    last_error, last_checked_at, created_at, updated_at
                )
                SELECT
                    id, 1, source_key, name, website_url, category, adapter, config_json, enabled,
                    last_status, last_latency_ms, last_jobs_found, total_jobs_pulled, consecutive_failures,
                    last_error, last_checked_at, created_at, updated_at
                FROM _job_sources_old;
                DROP TABLE _job_sources_old;
                """
            )

        # Migrate legacy `settings` table if it exists
        old_settings = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='settings'").fetchone()
        if old_settings:
            for r in conn.execute("SELECT key, value_json, updated_at FROM settings").fetchall():
                conn.execute(
                    "INSERT OR IGNORE INTO user_settings (user_id, key, value_json, updated_at) VALUES (1, ?, ?, ?)",
                    (r["key"], r["value_json"], r["updated_at"]),
                )


def seed_user_workspace(user_id: int, full_name: str = "", email: str = "", db_path: Path | None = None) -> None:
    """Ensure a user has default settings, starter LaTeX resume (if none), and the 16 default job platforms."""
    from app.services.latex_engine import SAMPLE_LATEX_RESUME, parse_latex_resume

    now = utc_now()
    with get_conn(db_path) as conn:
        # Profile
        prof_row = conn.execute(
            "SELECT value_json FROM user_settings WHERE user_id = ? AND key = 'profile'", (user_id,)
        ).fetchone()
        if not prof_row:
            prof = dict(DEFAULT_PROFILE)
            if full_name:
                prof["full_name"] = full_name
            if email:
                prof["email"] = email
            conn.execute(
                "INSERT INTO user_settings (user_id, key, value_json, updated_at) VALUES (?, 'profile', ?, ?)",
                (user_id, json.dumps(prof), now),
            )

        # Connections
        conn_row = conn.execute(
            "SELECT value_json FROM user_settings WHERE user_id = ? AND key = 'connections'", (user_id,)
        ).fetchone()
        if not conn_row:
            conn.execute(
                "INSERT INTO user_settings (user_id, key, value_json, updated_at) VALUES (?, 'connections', ?, ?)",
                (user_id, json.dumps(DEFAULT_CONNECTIONS), now),
            )

        # Starter resume
        res_count = conn.execute("SELECT COUNT(*) AS c FROM resumes WHERE user_id = ?", (user_id,)).fetchone()["c"]
        if res_count == 0:
            starter_tex = SAMPLE_LATEX_RESUME
            if full_name:
                starter_tex = starter_tex.replace("Alex Rivera", full_name)
            if email:
                starter_tex = starter_tex.replace("alex.rivera@example.com", email)
            parsed = parse_latex_resume(starter_tex)
            conn.execute(
                "INSERT INTO resumes (user_id, label, raw_tex, parsed_json, is_active, created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
                (user_id, "Starter LaTeX Resume (Replace with yours)", starter_tex, json.dumps(parsed), now, now),
            )

        # Default monitored platforms
        for src in DEFAULT_JOB_SOURCES:
            conn.execute(
                """
                INSERT OR IGNORE INTO job_sources (
                    user_id, source_key, name, website_url, category, adapter, config_json, enabled, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    src["source_key"],
                    src["name"],
                    src["website_url"],
                    src["category"],
                    src["adapter"],
                    json.dumps(src.get("config") or {}),
                    src["enabled"],
                    now,
                    now,
                ),
            )


def get_setting(key: str, user_id: int = 1, db_path: Path | None = None) -> dict[str, Any]:
    default = DEFAULT_PROFILE if key == "profile" else DEFAULT_CONNECTIONS if key == "connections" else {}
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT value_json FROM user_settings WHERE user_id = ? AND key = ?", (user_id, key)
        ).fetchone()
        if not row:
            return dict(default)
        loaded = json.loads(row["value_json"])
        merged = dict(default)
        merged.update(loaded)

    if key == "connections":
        if merged.get("llm_api_key"):
            merged["llm_api_key"] = unprotect_secret(merged["llm_api_key"])
        if merged.get("smtp_password"):
            merged["smtp_password"] = unprotect_secret(merged["smtp_password"])
    return merged


def save_setting(key: str, value: dict[str, Any], user_id: int = 1, db_path: Path | None = None) -> dict[str, Any]:
    to_store = dict(value)
    if key == "connections":
        if to_store.get("llm_api_key"):
            to_store["llm_api_key"] = protect_secret(to_store["llm_api_key"])
        if to_store.get("smtp_password"):
            to_store["smtp_password"] = protect_secret(to_store["smtp_password"])

    now = utc_now()
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO user_settings (user_id, key, value_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """,
            (user_id, key, json.dumps(to_store), now),
        )
    return value
