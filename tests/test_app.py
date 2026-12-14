"""End-to-end tests for AutoJobApply v2.1 (Auth, Multi-Tenant Isolation, AI Personalization, Monitor)."""

from __future__ import annotations

import http.cookiejar
import json
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import uvicorn

import app.db as db_mod
import app.main as main_mod
from app.services.auth import hash_password, verify_password
from app.services.job_discovery import detect_ats, score_job_against_resume
from app.services.latex_engine import SAMPLE_LATEX_RESUME, compute_latex_diff, parse_latex_resume, tailor_latex_resume
from app.services.vault import protect_secret, unprotect_secret


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class SessionClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def req(self, path: str, method: str = "GET", payload: dict | None = None) -> tuple[int, str]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        request = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            return err.code, err.read().decode("utf-8")


class AutoJobApplyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.orig_db = db_mod.DB_PATH
        self.orig_gen = db_mod.GENERATED_DIR
        self.orig_shot = db_mod.SCREENSHOT_DIR
        self.orig_prof = db_mod.BROWSER_PROFILE_DIR

        db_mod.DB_PATH = tmp_path / "test.db"
        db_mod.GENERATED_DIR = tmp_path / "generated"
        db_mod.SCREENSHOT_DIR = tmp_path / "screenshots"
        db_mod.BROWSER_PROFILE_DIR = tmp_path / "browser_profile"

    def tearDown(self) -> None:
        db_mod.DB_PATH = self.orig_db
        db_mod.GENERATED_DIR = self.orig_gen
        db_mod.SCREENSHOT_DIR = self.orig_shot
        db_mod.BROWSER_PROFILE_DIR = self.orig_prof
        self.tmp_dir.cleanup()

    def test_scrypt_and_vault_roundtrip(self) -> None:
        pw_hash = hash_password("MyStrongPass123!")
        self.assertTrue(verify_password("MyStrongPass123!", pw_hash))
        self.assertFalse(verify_password("WrongPass", pw_hash))

        secret = "s3cr3t-token-value-123"
        enc = protect_secret(secret)
        self.assertNotEqual(enc, secret)
        self.assertEqual(unprotect_secret(enc), secret)

    def test_latex_parse_tailor_and_diff(self) -> None:
        parsed = parse_latex_resume(SAMPLE_LATEX_RESUME)
        self.assertEqual(parsed["full_name"], "Alex Rivera")
        self.assertEqual(parsed["email"], "alex.rivera@example.com")
        self.assertIn("Python", parsed["skills"])

        tailored = tailor_latex_resume(
            SAMPLE_LATEX_RESUME,
            parsed,
            job_title="Senior FastAPI Engineer",
            company="Stripe",
            matched_skills=["FastAPI", "PostgreSQL", "Python"],
            missing_skills=["Kafka"],
        )
        self.assertIn("Target Role: Senior FastAPI Engineer at Stripe", tailored)
        diff = compute_latex_diff(SAMPLE_LATEX_RESUME, tailored)
        self.assertIn("Target Role: Senior FastAPI Engineer at Stripe", diff)

    def test_ats_detection_and_scoring(self) -> None:
        self.assertEqual(detect_ats("https://boards.greenhouse.io/stripe/jobs/123456"), ("greenhouse", "stripe", "123456"))
        parsed = parse_latex_resume(SAMPLE_LATEX_RESUME)
        scored = score_job_against_resume(
            {
                "title": "Senior Backend Engineer",
                "location": "Remote",
                "remote_type": "Remote",
                "tags": ["Python", "FastAPI"],
                "description": "Looking for a Python, FastAPI, PostgreSQL, Redis, and Docker engineer.",
            },
            parsed,
            db_mod.DEFAULT_PROFILE,
        )
        self.assertGreaterEqual(scored["match_score"], 75.0)

    def test_multi_user_auth_isolation_and_full_workflow(self) -> None:
        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        config = uvicorn.Config(main_mod.app, host="127.0.0.1", port=port, log_level="warning")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        anon = SessionClient(base_url)
        for _ in range(40):
            try:
                code, _ = anon.req("/api/health")
                if code == 200:
                    break
            except Exception:
                time.sleep(0.1)

        mock_jobs = {
            "jobs": [
                {
                    "external_id": "gh:stripe:999",
                    "source": "greenhouse:stripe",
                    "company": "Stripe",
                    "title": "Backend Engineer, Python & FastAPI",
                    "location": "Remote",
                    "remote_type": "Remote",
                    "salary": "$180k - $210k",
                    "url": "https://boards.greenhouse.io/stripe/jobs/999",
                    "apply_url": "https://boards.greenhouse.io/stripe/jobs/999",
                    "ats_type": "greenhouse",
                    "ats_board": "stripe",
                    "ats_job_id": "999",
                    "description": "Build distributed Python, FastAPI, PostgreSQL, and Redis services.",
                    "tags": ["Python", "FastAPI"],
                    "match_score": 91.5,
                    "matched_skills": ["Python", "FastAPI", "PostgreSQL", "Redis"],
                    "missing_skills": [],
                    "match_reason": "4 matched skills; remote-friendly",
                }
            ],
            "source_stats": {"greenhouse:stripe": {"count": 1, "error": ""}},
        }

        try:
            # 1. Unauthenticated calls are blocked with 401
            self.assertEqual(anon.req("/api/dashboard")[0], 401)
            self.assertEqual(anon.req("/api/sources")[0], 401)
            self.assertEqual(anon.req("/api/credentials")[0], 401)

            # 2. User A registers and receives HttpOnly session cookie
            user_a = SessionClient(base_url)
            code, reg_a = user_a.req(
                "/api/auth/register",
                "POST",
                {"full_name": "Alice Tester", "email": "alice@example.com", "password": "Password123!"},
            )
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(reg_a)["user"]["email"], "alice@example.com")

            # User A stores credential & runs Auto-Pilot
            code, _ = user_a.req(
                "/api/credentials",
                "POST",
                {"service_name": "LinkedIn", "username": "alice@example.com", "secret": "alice-pass"},
            )
            self.assertEqual(code, 200)

            with (
                patch("app.services.autopilot.discover_jobs", return_value=mock_jobs),
                patch(
                    "app.services.form_inspector._fetch_greenhouse_questions",
                    return_value=[
                        {"name": "first_name", "label": "First Name", "type": "input_text", "required": True, "options": []},
                        {"name": "why_stripe", "label": "Why Stripe?", "type": "textarea", "required": True, "options": []},
                    ],
                ),
            ):
                code, ap_raw = user_a.req("/api/autopilot/run", "POST", {"query": "Python"})
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(ap_raw)["prepared_count"], 1)

            _, dash_a = user_a.req("/api/dashboard")
            job_id_a = json.loads(dash_a)["jobs"][0]["id"]

            # 3. User B registers — strictly isolated from User A's jobs & credentials!
            user_b = SessionClient(base_url)
            code, _ = user_b.req(
                "/api/auth/register",
                "POST",
                {"full_name": "Bob Candidate", "email": "bob@example.com", "password": "Password456!"},
            )
            self.assertEqual(code, 200)

            _, dash_b_raw = user_b.req("/api/dashboard")
            dash_b = json.loads(dash_b_raw)
            self.assertEqual(dash_b["counts"]["total"], 0)
            self.assertEqual(dash_b["resume"]["parsed"]["full_name"], "Bob Candidate")

            _, creds_b_raw = user_b.req("/api/credentials")
            self.assertEqual(len(json.loads(creds_b_raw)["items"]), 0)

            # User B cannot access User A's application or job
            self.assertEqual(user_b.req(f"/api/applications/{job_id_a}")[0], 404)
            self.assertEqual(user_b.req(f"/api/applications/{job_id_a}/approve", "POST", {})[0], 404)

            # 4. User A logs out -> 401 -> logs back in -> 200
            self.assertEqual(user_a.req("/api/auth/logout", "POST", {})[0], 200)
            self.assertEqual(user_a.req("/api/dashboard")[0], 401)
            self.assertEqual(
                user_a.req("/api/auth/login", "POST", {"email": "alice@example.com", "password": "Password123!"})[0],
                200,
            )
            self.assertEqual(user_a.req(f"/api/applications/{job_id_a}")[0], 200)

            # 5. Platform monitor works per-user
            with patch("app.services.source_monitor._fetch_rss_feed", return_value=[{"title": "Eng"}]):
                code, _ = user_b.req(
                    "/api/sources",
                    "POST",
                    {"name": "Custom Board", "website_url": "https://example.com", "adapter": "rss", "feed_url": "https://example.com/feed.rss"},
                )
                self.assertEqual(code, 200)
                code, chk_raw = user_b.req("/api/sources/custom_board/check", "POST", {})
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(chk_raw)["status"], "healthy")
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
