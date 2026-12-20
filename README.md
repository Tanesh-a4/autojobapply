---
title: AutoJobApply
emoji: 🚀
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
---

# AutoJobApply

Multi-user, LaTeX-first job discovery, AI personalization, monitored multi-platform ingestion, and human-in-the-loop approval dashboard built with FastAPI, SQLite, and vanilla ES modules.

---

## Core Capabilities

- **Multi-User Auth & Isolation**: Scrypt password hashing, `HttpOnly` cookie sessions (`aja_session`), and strict per-user isolation across resumes, settings, credentials, jobs, applications, screenshots, and browser profiles.
- **LaTeX Studio (`.tex`)**: Upload or paste a master `.tex` resume; parses contact info, links, skills, and sections, tailors `.tex` per job with live diffs, compiles to PDF (`pdflatex`, `xelatex`, `tectonic`, or `lualatex` when installed), and provides a browser Print-to-PDF HTML preview (`/api/resume/print`).
- **Full Per-Job AI Personalization**: Supports **OpenAI**, **Google Gemini**, **Anthropic Claude**, **Ollama** (local), and **OpenAI-compatible** endpoints to tailor LaTeX summaries, skill ordering, cover letters, recruiter notes, and ATS screening answers (with a deterministic rule-based fallback when no LLM is configured).
- **Monitored Multi-Platform Discovery**: Fetches and tracks health metrics (`ms` latency, uptime, jobs pulled) across **Remotive**, **Himalayas**, **RemoteOK**, **Arbeitnow**, **Jobicy**, **The Muse**, **Hacker News Jobs**, **WeWorkRemotely**, **Hiring.cafe**, **Greenhouse**, **Lever**, **Ashby**, **SmartRecruiters**, **Workable**, custom RSS/Atom feeds, and Playwright browser portals (**LinkedIn**, **Wellfound**).
- **Autonomous Auto-Pilot & Approval Queue**: Background scheduler discovers roles on a configurable interval, scores matches against your active LaTeX resume, pre-fills ATS forms (with optional Playwright screenshots and auto-submit above a score threshold), and stages packets for review alongside a Kanban pipeline tracker.
- **Encrypted Credentials Vault**: Encrypts AI API keys, SMTP passwords, and portal logins at rest using **Windows DPAPI** (`win32crypt` via `pywin32` on Windows, with an obfuscated fallback on other OSes).

---

## Prerequisites

- **Python 3.10+** (tested on Python 3.12) and `pip`
- **Optional — Playwright + Chromium**: Required only for live browser screenshots, persistent authenticated portal sessions (`LinkedIn`, `Wellfound`), and browser auto-fill/auto-submit.
- **Optional — LaTeX Compiler**: `pdflatex`, `xelatex`, `tectonic`, or `lualatex` on `PATH` (or configured via custom path in Connections) for direct `.tex` -> `.pdf` compilation. Without one, AutoJobApply still generates tailored `.tex` files and printable HTML previews.

---

## Setup Instructions

### 1. Clone or Open the Project

```powershell
cd d:\autojobapply
```

### 2. Create and Activate a Virtual Environment

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

> If PowerShell blocks script execution, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first, or run `.venv\Scripts\python.exe` directly.

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install Python Dependencies

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. (Optional) Enable Browser Automation (Playwright + Chromium)

Install Playwright and the Chromium browser binary if you want live ATS form screenshots, persistent authenticated login sessions, or automated browser submission:

```bash
pip install playwright
playwright install chromium
```

### 5. (Optional) Install a LaTeX Compiler for PDF Compilation

Install any one of the supported compilers and ensure it is available on your system `PATH` (or specify its executable path in the app's **Connections** settings):

- **Windows**: [MiKTeX](https://miktex.org/download), [TeX Live](https://www.tug.org/texlive/), or [Tectonic](https://tectonic-typesetting.github.io/) (`winget install Tectonic.Tectonic`)
- **macOS**: MacTeX or `brew install tectonic`
- **Linux (Debian/Ubuntu)**: `sudo apt install texlive-latex-base texlive-latex-extra` (or install `tectonic`)

---

## Running the Application

Start the server with the single-command launcher:

```bash
python run.py
```

By default, the server listens on `http://127.0.0.1:8000`. Open that URL in your browser.

### Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `PORT` | `8000` | Port for Uvicorn to listen on. |
| `HOST` | `127.0.0.1` (or `0.0.0.0` when `PORT` is set) | Host interface to bind to. |
| `DATA_DIR` | `./data` | Directory for SQLite DB, generated resumes, screenshots, and browser profiles. |
| `AJA_SECRET_KEY` | *(unset)* | Passphrase enabling Fernet AES-HMAC encryption for stored API keys and credentials on Linux/cloud. |
| `HF_TOKEN` | *(unset)* | Optional Hugging Face write token (`hf_...`) for free persistent dataset backup on HF Spaces. |
| `HF_DATASET_REPO` | *(unset)* | Optional private HF Dataset ID (e.g., `username/jobapply-data`) to sync SQLite & artifacts across Space restarts. |

Example (custom host/port):

**PowerShell:**
```powershell
$env:HOST = "0.0.0.0"
$env:PORT = "8080"
python run.py
```

**macOS / Linux:**
```bash
HOST=0.0.0.0 PORT=8080 python run.py
```

### Health Check

Verify the backend, Playwright status, detected LaTeX compiler, and vault backend at:

```text
GET http://127.0.0.1:8000/api/health
```

---

## First-Time In-App Configuration

1. **Create an Account**: Register and sign in on the web dashboard (`http://127.0.0.1:8000`).
2. **Upload or Edit Master Resume**: Open **LaTeX Studio**, paste or upload your `.tex` resume (or start from the built-in sample template), and save to parse your skills and profile fields.
3. **Configure Profile & Preferences**: Set target roles, preferred locations, work authorization, and default custom Q&A responses.
4. **Connect AI Provider (Optional)**: Under **Connections**, choose `openai`, `gemini`, `anthropic`, `ollama`, or `openai_compatible`, enter your model/API key (or local Ollama URL), and click **Test LLM**.
5. **Configure Job Sources & Auto-Pilot**: Enable/disable job boards, customize Greenhouse/Lever/Ashby/SmartRecruiters/Workable company slugs or RSS feeds, and optionally enable **Auto-Pilot** and **SMTP** email alerts.
6. **Persistent Portal Login (Optional, requires Playwright)**: Use **Launch Login Browser** to sign into authenticated portals like LinkedIn or Wellfound once; the session is saved per user under `data/browser_profile/user_<id>/`.

---

## Running Tests

Run the unit and end-to-end test suite using Python's built-in `unittest` runner (uses temporary directories and does not modify your live `data/` database):

```bash
python -m unittest discover -s tests -v
```

---

## Project Structure

```text
autojobapply/
├── run.py                      # Single-command Uvicorn launcher (reads HOST/PORT)
├── requirements.txt            # Python dependencies
├── README.md                   # Setup and usage documentation
├── PRODUCT.md                  # Product specification and principles
├── app/
│   ├── main.py                 # FastAPI app, auth, dashboard & workflow APIs
│   ├── db.py                   # SQLite WAL schema, defaults, per-user storage helpers
│   ├── services/
│   │   ├── auth.py             # Scrypt password hashing & HttpOnly session tokens
│   │   ├── autopilot.py        # Background discovery, scoring & staging scheduler
│   │   ├── browser_filler.py   # Optional Playwright Chromium form filler & screenshots
│   │   ├── form_inspector.py   # ATS HTML form parsing & autofill bookmarklet builder
│   │   ├── job_discovery.py    # Multi-platform job scrapers, RSS/ATS adapters & scoring
│   │   ├── latex_engine.py     # .tex parser, tailoring, diffs, HTML & PDF compilation
│   │   ├── llm_client.py       # Zero-dependency HTTP client for OpenAI/Gemini/Claude/Ollama
│   │   ├── notifier.py         # Optional STARTTLS SMTP approval notifications
│   │   ├── pipeline.py         # Application preparation, approval & submission workflow
│   │   ├── source_monitor.py   # Live source health checks, latency & error logs
│   │   └── vault.py            # Windows DPAPI (win32crypt) & fallback secret storage
│   └── static/
│       ├── index.html          # Single-page dashboard UI
│       ├── styles.css          # Application styles
│       └── app.js              # Vanilla ES module frontend
├── data/                       # Created automatically at runtime (SQLite DB & artifacts)
└── tests/
    └── test_app.py             # End-to-end and unit tests
```
