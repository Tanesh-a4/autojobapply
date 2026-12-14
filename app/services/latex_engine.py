"""LaTeX resume parser, job-specific tailor, compiler, and HTML renderer."""

from __future__ import annotations

import difflib
import html
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

SAMPLE_LATEX_RESUME = r"""\documentclass[letterpaper,11pt]{article}
\usepackage[empty]{fullpage}
\usepackage{titlesec}
\usepackage{enumitem}
\usepackage[hidelinks]{hyperref}
\usepackage{tabularx}

\titleformat{\section}{\vspace{-4pt}\scshape\raggedright\large}{}{0em}{}[\color{black}\titlerule \vspace{-5pt}]

\begin{document}

\begin{center}
    \textbf{\Huge \scshape Alex Rivera} \\ \vspace{2pt}
    San Francisco, CA $|$
    \href{mailto:alex.rivera@example.com}{alex.rivera@example.com} $|$
    +1-415-555-0192 $|$
    \href{https://linkedin.com/in/alexrivera}{linkedin.com/in/alexrivera} $|$
    \href{https://github.com/alexrivera}{github.com/alexrivera}
\end{center}

\section{Summary}
Full-stack and backend software engineer with 4 years of experience building distributed Python/FastAPI and TypeScript/React microservices, PostgreSQL data pipelines, and AI-powered automation workflows.

\section{Technical Skills}
\begin{itemize}[leftmargin=0.15in, label={}]
    \small{\item{
     \textbf{Languages}{: Python, TypeScript, JavaScript, SQL, Go, Bash} \\
     \textbf{Frameworks}{: FastAPI, Django, React, Next.js, Node.js, Playwright} \\
     \textbf{Cloud \& Data}{: PostgreSQL, Redis, Docker, Kubernetes, AWS, GitHub Actions, REST APIs, GraphQL} \\
     \textbf{AI \& ML}{: LLM Agents, RAG, OpenAI API, Gemini API, scikit-learn, Vector Search}
    }}
\end{itemize}

\section{Experience}
\begin{itemize}[leftmargin=0.15in, label={}]
  \item \textbf{Senior Backend Engineer} \hfill \textit{Jan 2024 -- Present} \\
  \textit{CloudScale Systems, San Francisco, CA}
  \begin{itemize}
    \item Architected high-throughput Python FastAPI microservices processing 12M+ daily webhook events with PostgreSQL and Redis.
    \item Built automated Playwright browser QA and ingestion pipelines, reducing manual ops review time by 68\%.
    \item Implemented LLM-assisted document extraction and semantic matching using OpenAI and vector embeddings.
  \end{itemize}

  \item \textbf{Software Engineer} \hfill \textit{Jun 2021 -- Dec 2023} \\
  \textit{FinPulse Tech, Remote}
  \begin{itemize}
    \item Developed React + TypeScript customer dashboards and REST/GraphQL APIs serving 85k monthly active users.
    \item Containerized services with Docker and automated CI/CD deployments via GitHub Actions on AWS ECS.
  \end{itemize}
\end{itemize}

\section{Projects}
\begin{itemize}[leftmargin=0.15in, label={}]
  \item \textbf{DocuFlow AI} $|$ \emph{Python, FastAPI, PostgreSQL, React, Docker}
  \begin{itemize}
    \item Built an end-to-end document parser and human-in-the-loop approval workflow with automated PDF generation.
  \end{itemize}
\end{itemize}

\section{Education}
\begin{itemize}[leftmargin=0.15in, label={}]
  \item \textbf{B.S. in Computer Science}, University of California, Davis \hfill \textit{2017 -- 2021}
\end{itemize}

\end{document}
"""

KNOWN_SKILLS = [
    "python", "typescript", "javascript", "java", "go", "golang", "rust", "c++", "c#", "sql", "bash",
    "fastapi", "django", "flask", "react", "next.js", "nextjs", "vue", "angular", "node.js", "nodejs",
    "express", "spring boot", "graphql", "rest", "rest apis", "grpc", "websockets",
    "postgresql", "postgres", "mysql", "mongodb", "redis", "sqlite", "elasticsearch", "kafka",
    "docker", "kubernetes", "k8s", "aws", "gcp", "azure", "terraform", "linux", "ci/cd", "github actions",
    "playwright", "selenium", "puppeteer", "pytest", "playwright",
    "machine learning", "deep learning", "pytorch", "tensorflow", "scikit-learn", "pandas", "numpy",
    "llm", "llms", "llm agents", "rag", "openai", "gemini", "langchain", "vector search", "nlp",
    "html", "css", "tailwind", "microservices", "distributed systems", "git",
]


def _strip_latex_comments(tex: str) -> str:
    lines = []
    for line in tex.splitlines():
        # Remove unescaped % comments
        cleaned = re.sub(r"(?<!\\)%.*$", "", line)
        lines.append(cleaned)
    return "\n".join(lines)


def _clean_latex_text(text: str) -> str:
    if not text:
        return ""
    s = text
    # Strip structural LaTeX environment/preamble directives including their arguments
    s = re.sub(r"\\(?:begin|end)\{[^}]*\}(?:\[[^\]]*\])?", " ", s)
    s = re.sub(r"\\(?:documentclass|usepackage|pagestyle|thispagestyle|geometry|hypersetup|setlength|addtolength|renewcommand|newcommand|titleformat)\*?(?:\[[^\]]*\])?(?:\{[^}]*\})*", " ", s)
    # Convert \href{url}{label} -> label
    s = re.sub(r"\\href\{([^}]*)\}\{([^}]*)\}", r"\2", s)
    s = re.sub(r"\\url\{([^}]*)\}", r"\1", s)
    # Remove common formatting commands while keeping inner text (run twice for nesting)
    for _ in range(3):
        for cmd in ("textbf", "textit", "emph", "textsc", "scshape", "underline", "small", "footnotesize", "large", "Large", "LARGE", "huge", "Huge", "textrm", "texttt", "textsf"):
            s = re.sub(rf"\\{cmd}\{{([^{{}}]*)\}}", r"\1", s)
        s = re.sub(r"\\color\{[^}]*\}", "", s)
    s = s.replace(r"\&", "&").replace(r"\%", "%").replace(r"\$", "$").replace(r"\_", "_").replace(r"\#", "#")
    s = s.replace("$|$", " | ").replace("--", "–")
    s = re.sub(r"\\(?:vspace|hspace|vskip|hskip)\*?\{[^}]*\}", " ", s)
    s = re.sub(r"\\hfill", " — ", s)
    s = re.sub(r"\\\\(?:\[[^\]]*\])?", "\n", s)
    s = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


def _extract_brace_groups(line: str) -> list[str]:
    groups: list[str] = []
    depth = 0
    start = -1
    for i, ch in enumerate(line):
        if ch == "{" and (i == 0 or line[i - 1] != "\\"):
            if depth == 0:
                start = i + 1
            depth += 1
        elif ch == "}" and (i == 0 or line[i - 1] != "\\"):
            depth -= 1
            if depth == 0 and start != -1:
                groups.append(line[start:i])
                start = -1
    return groups


def parse_latex_resume(raw_tex: str) -> dict[str, Any]:
    """Parse key contact info, sections, skills, and plain text from a LaTeX resume."""
    no_comments = _strip_latex_comments(raw_tex)

    # Extract href URLs before stripping
    hrefs = re.findall(r"\\href\{([^}]+)\}\{([^}]*)\}", no_comments)
    email = ""
    linkedin = ""
    github = ""
    portfolio = ""

    for url, _label in hrefs:
        u = url.strip()
        if u.startswith("mailto:"):
            email = u.replace("mailto:", "").strip()
        elif "linkedin.com" in u.lower():
            linkedin = u
        elif "github.com" in u.lower():
            github = u
        elif u.startswith("http") and not portfolio:
            portfolio = u

    plain_all = _clean_latex_text(no_comments)

    if not email:
        m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", plain_all)
        if m:
            email = m.group(0)

    if not linkedin:
        m = re.search(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[\w-]+", plain_all, re.I)
        if m:
            linkedin = m.group(0) if m.group(0).startswith("http") else "https://" + m.group(0)

    if not github:
        m = re.search(r"(?:https?://)?(?:www\.)?github\.com/[\w-]+", plain_all, re.I)
        if m:
            github = m.group(0) if m.group(0).startswith("http") else "https://" + m.group(0)

    phone = ""
    m_phone = re.search(r"(\+?\d[\d\s().-]{8,}\d)", plain_all)
    if m_phone:
        phone = m_phone.group(1).strip()

    # Extract document body
    body_match = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", no_comments, re.S)
    body = body_match.group(1) if body_match else no_comments

    # Split into header + sections
    section_pattern = re.compile(r"\\section\*?\{([^}]+)\}")
    matches = list(section_pattern.finditer(body))

    header_raw = body[: matches[0].start()] if matches else body[:600]
    header_clean = _clean_latex_text(header_raw)
    header_lines = [ln.strip() for ln in header_clean.splitlines() if ln.strip()]

    full_name = ""
    if header_lines:
        candidate = header_lines[0].split("|")[0].strip()
        if len(candidate.split()) <= 5 and "@" not in candidate:
            full_name = candidate

    location = ""
    for ln in header_lines[1:4]:
        for part in re.split(r"\||•|·", ln):
            p = part.strip()
            if p and "@" not in p and "http" not in p.lower() and not re.search(r"\d{4,}", p) and "linkedin" not in p.lower() and "github" not in p.lower():
                if 2 <= len(p) <= 45:
                    location = p
                    break
        if location:
            break

    sections: list[dict[str, Any]] = []
    for idx, match in enumerate(matches):
        sec_title = _clean_latex_text(match.group(1))
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
        sec_raw = body[start:end]

        # Extract items / resumeItems / subheadings cleanly
        items: list[str] = []
        # Detect \resumeSubheading{a}{b}{c}{d}
        for sub in re.finditer(r"\\resumeSubheading\s*(\{.*\})", sec_raw):
            groups = _extract_brace_groups(sub.group(0))
            if groups:
                items.append(" | ".join(_clean_latex_text(g) for g in groups if g.strip()))

        cleaned_sec = _clean_latex_text(sec_raw)
        lines = [ln.strip() for ln in cleaned_sec.splitlines() if ln.strip()]
        if not items:
            items = lines

        sections.append(
            {
                "title": sec_title,
                "raw": sec_raw.strip(),
                "text": cleaned_sec,
                "lines": lines,
            }
        )

    # Extract skills from skills section + known skills scan
    skills: list[str] = []
    seen_lower: set[str] = set()

    for sec in sections:
        if "skill" in sec["title"].lower() or "technolog" in sec["title"].lower() or "competenc" in sec["title"].lower():
            for line in sec["lines"]:
                # strip category prefix like "Languages:"
                val = line.split(":", 1)[1] if ":" in line else line
                for token in re.split(r"[,|;/•·]", val):
                    t = token.strip().strip(".")
                    if 1 <= len(t) <= 35 and t.lower() not in seen_lower:
                        seen_lower.add(t.lower())
                        skills.append(t)

    lower_plain = plain_all.lower()
    for ks in KNOWN_SKILLS:
        if re.search(rf"(?<![a-z0-9]){re.escape(ks)}(?![a-z0-9])", lower_plain):
            if ks not in seen_lower:
                seen_lower.add(ks)
                skills.append(ks.title() if len(ks) > 3 else ks.upper())

    summary = ""
    for sec in sections:
        if any(k in sec["title"].lower() for k in ("summary", "profile", "objective", "about")):
            summary = sec["text"]
            break

    return {
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "location": location,
        "linkedin_url": linkedin,
        "github_url": github,
        "portfolio_url": portfolio,
        "summary": summary,
        "skills": skills,
        "sections": [{"title": s["title"], "lines": s["lines"], "text": s["text"]} for s in sections],
        "plain_text": plain_all,
    }


def _escape_latex(text: str) -> str:
    return (
        text.replace("\\", "")
        .replace("&", r"\&")
        .replace("%", r"\%")
        .replace("$", r"\$")
        .replace("#", r"\#")
        .replace("_", r"\_")
    )


def tailor_latex_resume(
    raw_tex: str,
    parsed: dict[str, Any],
    job_title: str,
    company: str,
    matched_skills: list[str],
    missing_skills: list[str],
    llm_summary_note: str = "",
) -> str:
    """Create a job-tailored .tex variant by prioritizing matched skills & personalizing the Summary without fabricating facts."""
    banner = (
        f"% AutoJobApply Tailored Resume\n"
        f"% Target Role: {job_title} at {company}\n"
        f"% Matched Skills Prioritized: {', '.join(matched_skills[:12]) or 'General Match'}\n"
    )
    if missing_skills:
        banner += f"% Keywords to review/emphasize in interview: {', '.join(missing_skills[:8])}\n"

    tailored = raw_tex.lstrip()
    if tailored.startswith("% AutoJobApply"):
        tailored = re.sub(r"^(?:%.*\r?\n)+", "", tailored)

    # Reorder matched skills to the front inside any \textbf{...}{: ...} skill lines
    matched_lower = {s.lower() for s in matched_skills}

    def _reorder_skill_line(match: re.Match[str]) -> str:
        prefix = match.group(1)
        items_str = match.group(2)
        parts = [p.strip() for p in items_str.split(",") if p.strip()]
        prioritized = [p for p in parts if p.lower() in matched_lower]
        rest = [p for p in parts if p.lower() not in matched_lower]
        if prioritized and rest:
            return f"{prefix}{', '.join(prioritized + rest)}"
        return match.group(0)

    tailored = re.sub(
        r"(\\textbf\{[^}]+\}\{?\s*:\s*\}?\s*)([^\n\\}]+)",
        _reorder_skill_line,
        tailored,
    )

    # Personalize visible Summary section with a truthful target-role alignment sentence
    if matched_skills:
        top_skills = _escape_latex(", ".join(matched_skills[:5]))
        safe_role = _escape_latex(job_title)
        safe_company = _escape_latex(company)
        focus_sentence = f" Focused on applying {top_skills} to deliver high-impact outcomes for the {safe_role} role at {safe_company}."
        sum_pat = re.compile(r"(\\section\*?\{(?:Summary|Profile|Objective|About)\}\s*\r?\n)([^\n\\][^\n]*)", re.I)
        if sum_pat.search(tailored):
            tailored = sum_pat.sub(lambda m: f"{m.group(1)}{m.group(2).rstrip()}{focus_sentence}", tailored, count=1)

    if llm_summary_note:
        safe_note = _escape_latex(llm_summary_note)
        banner += f"% AI Tailoring Suggestion: {safe_note}\n"

    return banner + "\n" + tailored


def tailor_latex_resume_full(
    raw_tex: str,
    parsed: dict[str, Any],
    job: dict[str, Any],
    matched_skills: list[str],
    missing_skills: list[str],
    connections: dict[str, Any],
) -> dict[str, Any]:
    """Tailor LaTeX resume using connected AI (if configured) with validated deterministic fallback."""
    from app.services.llm_client import ai_personalize_latex

    if (connections.get("llm_provider") or "none").lower() != "none":
        ai_res = ai_personalize_latex(connections, raw_tex, job, matched_skills, missing_skills)
        if ai_res and ai_res.get("tailored_tex"):
            return {
                "tailored_tex": ai_res["tailored_tex"],
                "changes_summary": ai_res["changes_summary"] or [f"AI tailored Summary, Skills, and Bullet phrasing for {job.get('title')} at {job.get('company')}."],
                "mode": "ai",
            }

    det_tex = tailor_latex_resume(
        raw_tex=raw_tex,
        parsed=parsed,
        job_title=job.get("title") or "",
        company=job.get("company") or "",
        matched_skills=matched_skills,
        missing_skills=missing_skills,
    )
    notes = [
        f"Prioritized {len(matched_skills)} matched skill(s) ({', '.join(matched_skills[:5]) or 'general'}) first in Technical Skills.",
        f"Personalized Summary focus for {job.get('title')} at {job.get('company')}.",
    ]
    if missing_skills:
        notes.append(f"Flagged {len(missing_skills)} job keyword(s) to double-check: {', '.join(missing_skills[:4])}.")
    return {
        "tailored_tex": det_tex,
        "changes_summary": notes,
        "mode": "rule-based",
    }


def detect_latex_compiler(preference: str = "auto", custom_path: str = "") -> str | None:
    if preference == "custom" and custom_path and Path(custom_path).exists():
        return custom_path
    candidates = ["pdflatex", "xelatex", "tectonic", "lualatex"]
    if preference in candidates:
        found = shutil.which(preference)
        if found:
            return found
    for cand in candidates:
        found = shutil.which(cand)
        if found:
            return found
    return None


def compile_latex_to_pdf(
    tex_content: str,
    output_dir: Path,
    filename_stem: str,
    compiler_pref: str = "auto",
    custom_path: str = "",
) -> dict[str, Any]:
    """Compile a LaTeX string to PDF if a compiler is installed; otherwise return clear status."""
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", filename_stem).strip("_") or "resume"
    tex_path = output_dir / f"{safe_stem}.tex"
    tex_path.write_text(tex_content, encoding="utf-8")

    compiler = detect_latex_compiler(compiler_pref, custom_path)
    if not compiler:
        return {
            "ok": False,
            "compiler": None,
            "tex_path": str(tex_path),
            "pdf_path": "",
            "message": "No local LaTeX compiler (pdflatex/xelatex/tectonic) found on PATH. Browser Print-to-PDF preview is ready.",
        }

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        tmp_tex = tmp_dir / f"{safe_stem}.tex"
        tmp_tex.write_text(tex_content, encoding="utf-8")
        compiler_name = Path(compiler).stem.lower()
        if "tectonic" in compiler_name:
            cmd = [compiler, str(tmp_tex), "--outdir", str(tmp_dir)]
        else:
            cmd = [compiler, "-interaction=nonstopmode", "-halt-on-error", f"-output-directory={tmp_dir}", str(tmp_tex)]

        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            tmp_pdf = tmp_dir / f"{safe_stem}.pdf"
            if proc.returncode == 0 and tmp_pdf.exists():
                dest_pdf = output_dir / f"{safe_stem}.pdf"
                shutil.copy2(tmp_pdf, dest_pdf)
                return {
                    "ok": True,
                    "compiler": compiler,
                    "tex_path": str(tex_path),
                    "pdf_path": str(dest_pdf),
                    "message": f"Compiled successfully via {Path(compiler).name}",
                }
            return {
                "ok": False,
                "compiler": compiler,
                "tex_path": str(tex_path),
                "pdf_path": "",
                "message": (proc.stderr or proc.stdout or "LaTeX compilation failed")[-500:],
            }
        except Exception as exc:
            return {
                "ok": False,
                "compiler": compiler,
                "tex_path": str(tex_path),
                "pdf_path": "",
                "message": str(exc),
            }


def render_resume_html(parsed: dict[str, Any], job_title: str = "", company: str = "") -> str:
    """Render parsed LaTeX resume as a clean, ATS-friendly printable HTML document."""
    name = html.escape(parsed.get("full_name") or "Candidate Resume")
    contacts = [
        parsed.get("location") or "",
        parsed.get("email") or "",
        parsed.get("phone") or "",
        parsed.get("linkedin_url") or "",
        parsed.get("github_url") or "",
        parsed.get("portfolio_url") or "",
    ]
    contact_line = " &middot; ".join(html.escape(c) for c in contacts if c)

    sections_html = []
    for sec in parsed.get("sections", []):
        title = html.escape(sec.get("title", ""))
        lines_html = "".join(f"<li>{html.escape(ln)}</li>" for ln in sec.get("lines", []) if ln.strip())
        sections_html.append(
            f"""
            <section class="resume-section">
              <h2>{title}</h2>
              <ul>{lines_html}</ul>
            </section>
            """
        )

    subtitle = ""
    if job_title or company:
        subtitle = f'<p class="tailored-note">Tailored for {html.escape(job_title)} {("at " + html.escape(company)) if company else ""}</p>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{name} — Resume</title>
  <style>
    @page {{ size: letter; margin: 0.55in; }}
    body {{
      font-family: "Georgia", "Times New Roman", serif;
      color: #111827;
      background: #ffffff;
      max-width: 820px;
      margin: 0 auto;
      padding: 28px 32px;
      line-height: 1.45;
      font-size: 14px;
    }}
    header {{ text-align: center; border-bottom: 1.5px solid #111827; padding-bottom: 10px; margin-bottom: 14px; }}
    h1 {{ margin: 0 0 6px; font-size: 24px; letter-spacing: 0.03em; text-transform: uppercase; }}
    .contacts {{ font-size: 12.5px; color: #374151; }}
    .tailored-note {{ font-family: system-ui, sans-serif; font-size: 11px; color: #4b5563; margin-top: 6px; }}
    .resume-section {{ margin-bottom: 14px; }}
    .resume-section h2 {{
      font-size: 13px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      border-bottom: 1px solid #9ca3af;
      margin: 0 0 6px;
      padding-bottom: 2px;
    }}
    ul {{ margin: 0; padding-left: 18px; }}
    li {{ margin-bottom: 3px; }}
    @media print {{
      .no-print {{ display: none; }}
      body {{ padding: 0; }}
    }}
    .print-bar {{
      font-family: system-ui, sans-serif;
      display: flex;
      justify-content: flex-end;
      margin-bottom: 12px;
    }}
    .print-btn {{
      padding: 8px 14px;
      border-radius: 6px;
      border: 1px solid #2563eb;
      background: #2563eb;
      color: #fff;
      cursor: pointer;
      font-weight: 600;
    }}
  </style>
</head>
<body>
  <div class="print-bar no-print">
    <button type="button" class="print-btn" onclick="window.print()">Print / Save as PDF</button>
  </div>
  <header>
    <h1>{name}</h1>
    <div class="contacts">{contact_line}</div>
    {subtitle}
  </header>
  {"".join(sections_html)}
</body>
</html>"""


def compute_latex_diff(master_tex: str, tailored_tex: str) -> str:
    """Return a clean unified diff showing what changed between master and tailored LaTeX."""
    diff_lines = list(
        difflib.unified_diff(
            master_tex.splitlines(),
            tailored_tex.splitlines(),
            fromfile="master_resume.tex",
            tofile="tailored_resume.tex",
            lineterm="",
            n=2,
        )
    )
    return "\n".join(diff_lines) if diff_lines else "No line changes from master .tex."
