"""LaTeX resume parser, job-specific tailor, compiler, and HTML renderer."""

from __future__ import annotations

import difflib
import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

LATEX_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "latex_templates"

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


def _find_matching_brace(text: str, open_idx: int) -> int:
    """Return index of the matching unescaped '}' for text[open_idx] == '{', or -1."""
    if open_idx < 0 or open_idx >= len(text) or text[open_idx] != "{":
        return -1
    depth = 0
    i = open_idx
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _strip_macro_balanced(text: str, names: tuple[str, ...], brace_args: int = 1, optional_bracket: bool = False) -> str:
    """Remove LaTeX macros and a fixed number of following balanced brace arguments."""
    pattern = re.compile(r"\\(?:" + "|".join(re.escape(n) for n in names) + r")\*?(?![a-zA-Z])")
    out: list[str] = []
    pos = 0
    while True:
        m = pattern.search(text, pos)
        if not m:
            out.append(text[pos:])
            break
        out.append(text[pos : m.start()])
        i = m.end()
        if optional_bracket:
            while i < len(text) and text[i] in " \t":
                i += 1
            if i < len(text) and text[i] == "[":
                end_b = text.find("]", i + 1)
                if end_b != -1:
                    i = end_b + 1
        for _ in range(brace_args):
            while i < len(text) and text[i] in " \t":
                i += 1
            if i < len(text) and text[i] == "{":
                end_c = _find_matching_brace(text, i)
                if end_c != -1:
                    i = end_c + 1
                else:
                    break
            else:
                break
        out.append(" ")
        pos = i
    return "".join(out)


def _unwrap_href_balanced(text: str) -> str:
    """Replace \\href{url}{label} with label, handling nested braces inside label."""
    pattern = re.compile(r"\\href(?![a-zA-Z])")
    out: list[str] = []
    pos = 0
    while True:
        m = pattern.search(text, pos)
        if not m:
            out.append(text[pos:])
            break
        out.append(text[pos : m.start()])
        i = m.end()
        while i < len(text) and text[i] in " \t":
            i += 1
        if i < len(text) and text[i] == "{":
            url_end = _find_matching_brace(text, i)
            if url_end != -1:
                j = url_end + 1
                while j < len(text) and text[j] in " \t":
                    j += 1
                if j < len(text) and text[j] == "{":
                    lbl_end = _find_matching_brace(text, j)
                    if lbl_end != -1:
                        out.append(text[j + 1 : lbl_end])
                        pos = lbl_end + 1
                        continue
        out.append(m.group(0))
        pos = m.end()
    return "".join(out)


def _clean_latex_text(text: str) -> str:
    if not text:
        return ""
    s = text
    # Strip macro definitions with balanced arguments (e.g. \newcommand{\tab}[1]{...})
    s = _strip_macro_balanced(s, ("newcommand", "renewcommand", "providecommand"), brace_args=1, optional_bracket=True)
    # After stripping \newcommand{\name}, remove any trailing [n]{body} on the same line
    s = re.sub(r"(?m)^\s*\[\d+\]\s*\{[^\n]*\}\s*$", " ", s)
    # Strip tabular column specification right after \begin{tabular}(*)[pos]{spec}
    tab_pat = re.compile(r"\\begin\{tabular\*?\}(?:\[[^\]]*\])?\s*\{")
    while True:
        m = tab_pat.search(s)
        if not m:
            break
        end_c = _find_matching_brace(s, m.end() - 1)
        if end_c == -1:
            break
        s = s[: m.start()] + " " + s[end_c + 1 :]
    # Strip two-argument preamble/layout macros (e.g. \setlength{\itemsep}{-4pt})
    s = _strip_macro_balanced(
        s,
        ("setlength", "addtolength"),
        brace_args=2,
        optional_bracket=True,
    )
    # Strip structural LaTeX environment/preamble directives including their arguments
    s = _strip_macro_balanced(
        s,
        (
            "documentclass",
            "usepackage",
            "pagestyle",
            "thispagestyle",
            "geometry",
            "hypersetup",
            "titleformat",
            "raisebox",
            "phantom",
            "hphantom",
            "vphantom",
            "vspace",
            "hspace",
            "vskip",
            "hskip",
            "color",
        ),
        brace_args=1,
        optional_bracket=True,
    )
    # Strip \begin{env} / \end{env} (including \begin{rSection}{title} which is handled separately)
    s = re.sub(r"\\(?:begin|end)\{[^}]*\}(?:\[[^\]]*\])?", " ", s)
    # Convert \href{url}{label} -> label (supports nested braces)
    s = _unwrap_href_balanced(s)
    s = re.sub(r"\\url\{([^}]*)\}", r"\1", s)
    # Remove common formatting commands while keeping inner text (run several times for nesting)
    for _ in range(4):
        for cmd in (
            "textbf", "textit", "emph", "textsc", "scshape", "underline",
            "small", "footnotesize", "large", "Large", "LARGE", "huge", "Huge",
            "textrm", "texttt", "textsf",
        ):
            s = re.sub(rf"\\{cmd}\{{([^{{}}]*)\}}", r"\1", s)
    # Protect escaped ampersands before removing tabular column separators
    s = s.replace(r"\&", "\x00AMP\x00")
    s = s.replace(r"\%", "%").replace(r"\$", "$").replace(r"\_", "_").replace(r"\#", "#")
    s = s.replace("$|$", " | ").replace("--", "–")
    s = s.replace("&", " ")
    s = s.replace("\x00AMP\x00", "&")
    # Remove LaTeX escaped spaces and non-breaking spaces
    s = s.replace("~", " ")
    s = re.sub(r"\\hfill", " — ", s)
    s = re.sub(r"\\\\(?:\[[^\]]*\])?", "\n", s)
    s = s.replace(r"\ ", " ")
    s = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"[ \t]+:", ":", s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"(?m)^\s*:\s*", "", s)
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
    phone = ""
    linkedin = ""
    github = ""
    portfolio = ""

    for url, _label in hrefs:
        u = url.strip()
        if u.startswith("mailto:") and not email:
            email = u.replace("mailto:", "").strip()
        elif u.startswith("tel:") and not phone:
            phone = u.replace("tel:", "").strip()
        elif "linkedin.com" in u.lower() and not linkedin:
            linkedin = u
        elif "github.com" in u.lower() and not github:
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

    if not phone:
        m_phone = re.search(r"(\+?\d[\d\s().-]{8,}\d)", plain_all)
        if m_phone:
            phone = m_phone.group(1).strip()

    # Extract document body
    body_match = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", no_comments, re.S)
    body = body_match.group(1) if body_match else no_comments

    # Find sections: support both \section{...} and \begin{rSection}{...}...\end{rSection}
    section_spans: list[tuple[int, int, int, str]] = []  # (start_of_header, start_of_content, end_of_content, title)

    rsec_pat = re.compile(r"\\begin\{rSection\}\s*\{")
    for m in rsec_pat.finditer(body):
        brace_open = m.end() - 1
        brace_close = _find_matching_brace(body, brace_open)
        if brace_close == -1:
            continue
        raw_title = body[brace_open + 1 : brace_close]
        content_start = brace_close + 1
        end_m = re.search(r"\\end\{rSection\}", body[content_start:])
        content_end = content_start + end_m.start() if end_m else len(body)
        section_spans.append((m.start(), content_start, content_end, _clean_latex_text(raw_title)))

    if not section_spans:
        sec_pat = re.compile(r"\\section\*?\s*\{")
        raw_hits: list[tuple[int, int, str]] = []
        for m in sec_pat.finditer(body):
            brace_open = m.end() - 1
            brace_close = _find_matching_brace(body, brace_open)
            if brace_close == -1:
                continue
            raw_hits.append((m.start(), brace_close + 1, _clean_latex_text(body[brace_open + 1 : brace_close])))
        for idx, (s_start, c_start, s_title) in enumerate(raw_hits):
            c_end = raw_hits[idx + 1][0] if idx + 1 < len(raw_hits) else len(body)
            section_spans.append((s_start, c_start, c_end, s_title))

    header_raw = body[: section_spans[0][0]] if section_spans else body[:600]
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
    for _s_start, content_start, content_end, sec_title in section_spans:
        sec_raw = body[content_start:content_end]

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
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    extra_paths: dict[str, list[Path]] = {
        "tectonic": [
            Path(local_app_data) / "Programs" / "tectonic" / "tectonic.exe" if local_app_data else Path(),
            LATEX_TEMPLATES_DIR.parent.parent / "tools" / "tectonic" / "tectonic.exe",
        ],
    }

    def _find(cand: str) -> str | None:
        found = shutil.which(cand)
        if found:
            return found
        for p in extra_paths.get(cand, []):
            if str(p) and p.is_file():
                return str(p)
        return None

    if preference in candidates:
        found = _find(preference)
        if found:
            return found
    for cand in candidates:
        found = _find(cand)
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
        if LATEX_TEMPLATES_DIR.is_dir():
            for cls_file in LATEX_TEMPLATES_DIR.glob("*.cls"):
                shutil.copy2(cls_file, tmp_dir / cls_file.name)
        tmp_tex = tmp_dir / f"{safe_stem}.tex"
        tmp_tex.write_text(tex_content, encoding="utf-8")
        compiler_name = Path(compiler).stem.lower()
        if "tectonic" in compiler_name:
            cmd = [compiler, str(tmp_tex), "--outdir", str(tmp_dir)]
        else:
            cmd = [compiler, "-interaction=nonstopmode", "-halt-on-error", f"-output-directory={tmp_dir}", str(tmp_tex)]

        try:
            timeout_s = 120 if "tectonic" in compiler_name else 45
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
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


def _render_section_body_html(title: str, lines: list[str]) -> str:
    """Format section lines to closely mirror resume.cls typography and layout."""
    title_l = title.lower()
    is_skills = any(k in title_l for k in ("skill", "technolog", "competenc"))
    out: list[str] = []

    if is_skills:
        rows: list[str] = []
        for raw_ln in lines:
            ln = raw_ln.strip()
            if not ln:
                continue
            if ":" in ln:
                label, val = ln.split(":", 1)
                rows.append(
                    f'<tr><td class="skill-key">{html.escape(label.strip())}</td>'
                    f'<td class="skill-val">: {html.escape(val.strip())}</td></tr>'
                )
            else:
                rows.append(
                    f'<tr><td class="skill-key"></td>'
                    f'<td class="skill-val skill-cont">{html.escape(ln)}</td></tr>'
                )
        return f'<table class="skills-table">{"".join(rows)}</table>' if rows else ""

    bullets: list[str] = []
    pending_title: str | None = None

    def _flush_pending_title(right: str = "") -> None:
        nonlocal pending_title
        if pending_title is not None:
            left_html = html.escape(pending_title)
            if right:
                out.append(
                    f'<div class="entry-row">'
                    f'<span class="entry-left">{left_html}</span>'
                    f'<span class="entry-right">{html.escape(right)}</span>'
                    f'</div>'
                )
            else:
                out.append(f'<div class="entry-sub">{left_html}</div>')
            pending_title = None

    def _flush_bullets() -> None:
        _flush_pending_title()
        if bullets:
            items = "".join(f"<li>{html.escape(b)}</li>" for b in bullets)
            out.append(f'<ul class="resume-bullets">{items}</ul>')
            bullets.clear()

    is_certs = any(k in title_l for k in ("certif", "award", "honor", "achievement"))

    for raw_ln in lines:
        ln = raw_ln.strip()
        if not ln:
            continue
        if " — " in ln:
            _flush_bullets()
            left, right = ln.split(" — ", 1)
            out.append(
                f'<div class="entry-row">'
                f'<span class="entry-left">{html.escape(left.strip())}</span>'
                f'<span class="entry-right">{html.escape(right.strip())}</span>'
                f'</div>'
            )
        elif ln.startswith("— "):
            right_txt = ln[2:].strip()
            if pending_title is not None:
                _flush_pending_title(right_txt)
            else:
                _flush_bullets()
                out.append(
                    f'<div class="entry-row">'
                    f'<span class="entry-left"></span>'
                    f'<span class="entry-right">{html.escape(right_txt)}</span>'
                    f'</div>'
                )
        elif is_certs:
            _flush_pending_title()
            bullets.append(ln)
        elif len(ln) <= 72 and not ln.endswith(".") and not bullets and (not out or out[-1].startswith('<div class="entry-row">')):
            _flush_pending_title()
            pending_title = ln
        elif len(ln) <= 72 and not ln.endswith(".") and bullets:
            # Flush previous item's bullets before starting a new entry title
            _flush_bullets()
            pending_title = ln
        else:
            _flush_pending_title()
            bullets.append(ln)

    _flush_bullets()
    return "\n".join(out)


def render_resume_html(parsed: dict[str, Any], job_title: str = "", company: str = "") -> str:
    """Render parsed LaTeX resume as a clean, ATS-friendly printable HTML document styled like resume.cls."""
    name = html.escape(parsed.get("full_name") or "Candidate Resume")
    location = (parsed.get("location") or "").strip()
    email = (parsed.get("email") or "").strip()
    phone = (parsed.get("phone") or "").strip()
    linkedin = (parsed.get("linkedin_url") or "").strip()
    github = (parsed.get("github_url") or "").strip()
    portfolio = (parsed.get("portfolio_url") or "").strip()

    svg_icon = lambda path_d: (
        f'<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">'
        f'<path fill="currentColor" d="{path_d}"/></svg>'
    )
    ic_loc = svg_icon("M12 2a7 7 0 0 0-7 7c0 5.25 7 13 7 13s7-7.75 7-13a7 7 0 0 0-7-7zm0 9.5a2.5 2.5 0 1 1 0-5 2.5 2.5 0 0 1 0 5z")
    ic_phone = svg_icon("M6.6 10.8a15.1 15.1 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.24c1.12.37 2.33.57 3.6.57a1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.27.2 2.48.57 3.6a1 1 0 0 1-.25 1l-2.22 2.2z")
    ic_mail = svg_icon("M20 4H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2zm0 4-8 5-8-5V6l8 5 8-5v2z")
    ic_in = svg_icon("M19 3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14zM8.3 18v-7H5.7v7h2.6zM7 9.9a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM18.3 18v-3.9c0-2.1-1.1-3.1-2.6-3.1-1.2 0-1.7.7-2 1.1V11H11v7h2.6v-3.5c0-.9.2-1.8 1.3-1.8s1.1 1 1.1 1.9V18h2.3z")
    ic_gh = svg_icon("M12 2a10 10 0 0 0-3.16 19.49c.5.09.68-.22.68-.48v-1.7c-2.78.6-3.37-1.34-3.37-1.34-.45-1.16-1.11-1.47-1.11-1.47-.91-.62.07-.61.07-.61 1 .07 1.53 1.03 1.53 1.03.89 1.53 2.34 1.09 2.91.83.09-.65.35-1.09.63-1.34-2.22-.25-4.55-1.11-4.55-4.94 0-1.09.39-1.98 1.03-2.68-.1-.25-.45-1.27.1-2.65 0 0 .84-.27 2.75 1.02A9.56 9.56 0 0 1 12 6.8c.85 0 1.71.11 2.51.33 1.91-1.29 2.75-1.02 2.75-1.02.55 1.38.2 2.4.1 2.65.64.7 1.03 1.59 1.03 2.68 0 3.84-2.34 4.68-4.57 4.93.36.31.68.92.68 1.85v2.75c0 .27.18.58.69.48A10 10 0 0 0 12 2z")
    ic_port = svg_icon("M20 7h-4V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v2H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2zm-10-2h4v2h-4V5z")

    contact_parts: list[str] = []
    if phone:
        tel_href = html.escape("tel:" + re.sub(r"[^\d+]", "", phone))
        contact_parts.append(f'<a href="{tel_href}">{ic_phone}{html.escape(phone)}</a>')
    if email:
        contact_parts.append(f'<a href="mailto:{html.escape(email)}">{ic_mail}{html.escape(email)}</a>')
    if linkedin:
        contact_parts.append(f'<a href="{html.escape(linkedin)}" target="_blank" rel="noopener">{ic_in}LinkedIn</a>')
    if github:
        contact_parts.append(f'<a href="{html.escape(github)}" target="_blank" rel="noopener">{ic_gh}GitHub</a>')
    if portfolio:
        contact_parts.append(f'<a href="{html.escape(portfolio)}" target="_blank" rel="noopener">{ic_port}Portfolio</a>')

    loc_html = f'<div class="location">{ic_loc}{html.escape(location)}</div>' if location else ""
    contact_line = " &nbsp;&nbsp; ".join(contact_parts)

    sections_html = []
    for sec in parsed.get("sections", []):
        title = sec.get("title", "")
        body_html = _render_section_body_html(title, sec.get("lines", []))
        sections_html.append(
            f"""
            <section class="resume-section">
              <h2>{html.escape(title)}</h2>
              {body_html}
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
    @page {{ size: letter; margin: 0.35in 0.4in; }}
    * {{ box-sizing: border-box; }}
    body {{
      font-family: "Times New Roman", "Georgia", serif;
      color: #111827;
      background: #f3f4f6;
      margin: 0;
      padding: 20px;
      line-height: 1.32;
      font-size: 13px;
    }}
    .page {{
      background: #ffffff;
      max-width: 820px;
      margin: 0 auto;
      padding: 28px 34px;
      box-shadow: 0 2px 14px rgba(0, 0, 0, 0.08);
    }}
    header {{
      text-align: center;
      margin-bottom: 10px;
    }}
    h1 {{
      margin: 0 0 3px;
      font-size: 26px;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
    }}
    .location {{
      font-size: 12px;
      color: #1f2937;
      margin-bottom: 3px;
    }}
    .contacts {{
      font-size: 11.5px;
      color: #1f2937;
    }}
    .contacts a {{
      color: #1d4ed8;
      text-decoration: underline;
    }}
    .ic {{
      width: 11px;
      height: 11px;
      vertical-align: -1.5px;
      margin-right: 3px;
      color: #1d4ed8;
    }}
    .location .ic {{
      color: #111827;
    }}
    .tailored-note {{
      font-family: system-ui, -apple-system, sans-serif;
      font-size: 11px;
      color: #4b5563;
      margin: 6px 0 0;
    }}
    .resume-section {{
      margin-top: 10px;
    }}
    .resume-section h2 {{
      font-size: 13px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      border-bottom: 1.25px solid #111827;
      margin: 0 0 5px;
      padding-bottom: 2px;
    }}
    .entry-row {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
      margin-top: 4px;
    }}
    .entry-left {{
      font-weight: 700;
    }}
    .entry-right {{
      font-style: italic;
      text-align: right;
      white-space: nowrap;
      font-size: 12px;
      color: #1f2937;
    }}
    .entry-sub {{
      font-style: italic;
      font-size: 12px;
      color: #1f2937;
      margin-bottom: 2px;
    }}
    .resume-bullets {{
      margin: 2px 0 4px;
      padding-left: 16px;
    }}
    .resume-bullets li {{
      margin-bottom: 2px;
    }}
    .skills-table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 12.2px;
    }}
    .skills-table td {{
      padding: 1px 0;
      vertical-align: top;
    }}
    .skill-key {{
      font-weight: 700;
      white-space: nowrap;
      padding-right: 6px;
      width: 105px;
    }}
    .skill-cont {{
      padding-left: 10px;
    }}
    @media print {{
      .no-print {{ display: none; }}
      body {{ background: #ffffff; padding: 0; }}
      .page {{ box-shadow: none; padding: 0; max-width: none; }}
    }}
    .print-bar {{
      font-family: system-ui, -apple-system, sans-serif;
      max-width: 820px;
      margin: 0 auto 12px;
      display: flex;
      justify-content: flex-end;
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
  <div class="page">
    <header>
      <h1>{name}</h1>
      {loc_html}
      <div class="contacts">{contact_line}</div>
      {subtitle}
    </header>
    {"".join(sections_html)}
  </div>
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
