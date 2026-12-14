# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Primary users**: Tech and engineering job seekers actively applying at scale on a deployed multi-user SaaS web platform.
- **Situation & job**: Candidates with an existing LaTeX (`.tex`) resume who want jobs discovered, matched, tailored, and applied to automatically across boards and ATS portals without repetitive manual form filling.

## Product Purpose

AutoJobApply automates the end-to-end job search and application pipeline: ingesting a candidate's master LaTeX resume, continuously monitoring and pulling openings from multiple job websites and ATS boards, personalizing the resume, cover letter, outreach note, and screening answers per role with AI, and submitting applications automatically or staging them in an optional Approval Queue. Success means candidates spend minutes reviewing high-signal matches (or running hands-off Auto-Pilot) rather than hours copying resume data into repetitive forms.

## Positioning

- **Full hands-off auto-apply with an optional review queue**: Built for autonomous execution via background Auto-Pilot and threshold-based auto-submission, while preserving a human-in-the-loop Approval Queue for candidates who want to inspect pre-filled packets, screenshots, and LaTeX diffs before giving a final "Yes".
- **LaTeX-first & per-job personalized**: Treats `.tex` source as the canonical resume artifact—rewriting the Summary, reordering matched skills, reframing experience/projects for each job description, and providing live diffs and printable/compiled PDFs rather than a generic static resume upload.

## Operating Context

- **Core workflows**: Sign Up / Sign In -> Master LaTeX Studio (`.tex` upload/editor + ATS parser + live preview) -> Monitored Multi-Platform Discovery & Health Telemetry -> Auto-Pilot Scheduler -> Optional Approval Queue (`Yes — Approve & Submit`, inline edits, screenshot & diff inspection, Universal AutoFill Bookmarklet) -> Pipeline & Kanban Tracker (`Discovered` through `Interviewing` and `Offer`).
- **Tools & documents**: Master `.tex` resumes, compiled PDFs (`pdflatex`/`xelatex`/`tectonic`) or browser Print-to-PDF HTML renders, persistent Chromium sessions (`Playwright`), and an OS-encrypted Credentials Vault (`Windows DPAPI` on Windows hosts) for portal logins and AI keys.

## Capabilities and Constraints

- **Multi-tenant authentication & isolation**: Scrypt password hashing, `HttpOnly` cookie sessions, and `user_id`-scoped resumes, settings, credentials, jobs, applications, screenshots, and browser profiles.
- **Hybrid AI & credentials model**: Supports BYOK (candidates connect their own OpenAI, Gemini, Anthropic, Ollama, or OpenAI-compatible keys and portal credentials) alongside planned platform-hosted AI keys with usage limits / paid SaaS tiers (tier quotas and billing integration are currently undecided/unimplemented).
- **Monitored multi-platform ingestion**: Supports Remotive, Himalayas, RemoteOK, Arbeitnow, Jobicy, The Muse, Hacker News Jobs, WeWorkRemotely, Hiring.cafe (MCP), Greenhouse, Lever, Ashby, SmartRecruiters, Workable, custom RSS/Atom feeds, and Playwright browser portals with live uptime, latency, and error diagnostics.
- **Automation & verification boundaries**: Never fabricates unconfirmed credentials in tailored resumes, and pauses cleanly on CAPTCHAs, anti-bot checks, or external login walls for user completion rather than bypassing security controls.
- **Live web runtime**: FastAPI + Uvicorn backend (`python run.py`, `http://127.0.0.1:8000` locally or `PORT`/`HOST` env vars in deployment) backed by SQLite WAL and vanilla HTML/CSS/JS modules in `app/static/`.

## Brand Commitments

- **Product name**: AutoJobApply.
- **Operational transparency**: Surface real platform health errors, match scoring rationale, and per-job AI personalization diffs honestly without hiding failures.

## Evidence on Hand

- Working multi-user FastAPI + SQLite application in `app/` (`main.py`, `db.py`, `services/`), vanilla ES module UI in `app/static/` (`index.html`, `styles.css`, `app.js`), starter LaTeX resume template (`SAMPLE_LATEX_RESUME` in `app/services/latex_engine.py`), and end-to-end test suite (`tests/test_app.py`).
- No customer testimonials, case studies, or live billing/usage metrics exist yet — do not fabricate any.

## Product Principles

1. **Zero busywork by default**: Automate discovery, tailoring, form mapping, and submission end-to-end; surface only high-signal decisions and exceptions.
2. **Every application tailored, never fabricated**: Personalize LaTeX summaries, skill ordering, cover letters, and screening answers to each job description while staying grounded in the user's real history.
3. **Inspectable autonomy**: Whether running full Auto-Pilot or Approval Queue mode, keep every change, form answer, screenshot, and platform health metric transparent and editable.
4. **Strict per-user isolation**: Protect each candidate's `.tex` resumes, API keys, portal credentials, and browser sessions as private tenant data.

## Accessibility & Inclusion

- Semantic HTML landmarks, keyboard-navigable controls, accessible native `<dialog>` modals and `popover="manual"` notifications, Unicode-safe name inputs, and support for `light`, `dark`, `system`, and `forced-colors` modes.
