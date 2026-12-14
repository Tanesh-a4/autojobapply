"""Multi-provider zero-dependency LLM client for full per-job personalization."""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any


def _post_json(url: str, headers: dict[str, str], payload: dict[str, Any], timeout: int = 45) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def call_llm(connections: dict[str, Any], system_prompt: str, user_prompt: str, max_tokens: int = 1200) -> str | None:
    """Call configured LLM provider. Returns None if not configured or on error."""
    provider = (connections.get("llm_provider") or "none").lower()
    api_key = (connections.get("llm_api_key") or "").strip()
    model = (connections.get("llm_model") or "").strip()
    base_url = (connections.get("llm_base_url") or "").strip().rstrip("/")

    if provider == "none":
        return None
    if provider != "ollama" and not api_key:
        return None

    try:
        if provider in ("openai", "openai_compatible"):
            endpoint = f"{base_url or 'https://api.openai.com/v1'}/chat/completions"
            res = _post_json(
                endpoint,
                {"Authorization": f"Bearer {api_key}"},
                {
                    "model": model or "gpt-4o-mini",
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "max_tokens": max_tokens,
                    "temperature": 0.35,
                },
            )
            return res["choices"][0]["message"]["content"].strip()

        if provider == "gemini":
            chosen_model = model or "gemini-2.5-flash"
            endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{chosen_model}:generateContent?key={api_key}"
            res = _post_json(
                endpoint,
                {},
                {
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.35},
                },
            )
            parts = res["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts).strip()

        if provider == "anthropic":
            endpoint = f"{base_url or 'https://api.anthropic.com'}/v1/messages"
            res = _post_json(
                endpoint,
                {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
                {
                    "model": model or "claude-3-5-sonnet-latest",
                    "max_tokens": max_tokens,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": user_prompt}],
                },
            )
            return "".join(b.get("text", "") for b in res.get("content", []) if b.get("type") == "text").strip()

        if provider == "ollama":
            endpoint = f"{base_url or 'http://localhost:11434'}/api/chat"
            res = _post_json(
                endpoint,
                {},
                {
                    "model": model or "llama3.1",
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            return res["message"]["content"].strip()
    except Exception:
        return None
    return None


def _extract_json_block(raw: str) -> dict[str, Any] | None:
    if not raw:
        return None
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.S)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def test_llm_connection(connections: dict[str, Any]) -> dict[str, Any]:
    provider = (connections.get("llm_provider") or "none").lower()
    if provider == "none":
        return {"ok": False, "message": "Select an LLM provider first (currently set to None / Rule-Based)."}
    if provider != "ollama" and not (connections.get("llm_api_key") or "").strip():
        return {"ok": False, "message": f"API key is required for {provider}."}

    try:
        reply = call_llm(
            connections,
            "You are a concise health-check assistant.",
            "Reply with exactly: CONNECTED",
            max_tokens=20,
        )
        if reply:
            return {"ok": True, "message": f"Connected ({provider} / {connections.get('llm_model') or 'default'}): {reply[:60]}"}
        return {"ok": False, "message": "LLM request returned empty response or failed. Check key, model name, and base URL."}
    except Exception as exc:
        return {"ok": False, "message": str(exc)}


def ai_personalize_latex(
    connections: dict[str, Any],
    master_tex: str,
    job: dict[str, Any],
    matched_skills: list[str],
    missing_skills: list[str],
) -> dict[str, Any] | None:
    """Use connected LLM to tailor the actual LaTeX resume (Summary, Skills ordering, bullet framing) safely."""
    system_prompt = (
        "You are an expert technical resume writer and LaTeX specialist. "
        "Tailor the candidate's LaTeX resume for the target job while remaining 100% truthful: "
        "NEVER fabricate companies, titles, degrees, dates, or skills not supported by the master resume. "
        "Do rewrite the Summary/Profile section to fit the role, reorder Technical Skills so matched skills appear first, "
        "and subtly rephrase existing experience/project bullets to highlight relevant work using the job's terminology. "
        "Preserve valid LaTeX syntax, escaping %, &, $, # properly. "
        "Respond strictly as JSON with keys: tailored_tex (full valid LaTeX document), changes_summary (array of 2-4 concise bullet strings explaining what was personalized)."
    )
    user_prompt = (
        f"TARGET JOB: {job.get('title')} at {job.get('company')} ({job.get('location')})\n"
        f"MATCHED SKILLS: {', '.join(matched_skills[:12])}\n"
        f"JOB KEYWORDS TO WATCH: {', '.join(missing_skills[:8])}\n"
        f"JOB DESCRIPTION:\n{(job.get('description') or '')[:2600]}\n\n"
        f"MASTER LATEX RESUME:\n{master_tex[:9000]}"
    )
    raw = call_llm(connections, system_prompt, user_prompt, max_tokens=2800)
    parsed = _extract_json_block(raw or "")
    if not parsed:
        return None
    tex = (parsed.get("tailored_tex") or "").strip()
    if "\\begin{document}" not in tex or "\\end{document}" not in tex:
        return None
    notes = parsed.get("changes_summary") or []
    if not isinstance(notes, list):
        notes = [str(notes)]
    return {
        "tailored_tex": tex,
        "changes_summary": [str(n).strip() for n in notes if str(n).strip()],
    }


def ai_personalize_outreach_and_answers(
    connections: dict[str, Any],
    parsed_resume: dict[str, Any],
    profile: dict[str, Any],
    job: dict[str, Any],
    matched_skills: list[str],
    questions: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """In one structured LLM call, generate tailored cover letter, recruiter note, and answers to custom form questions."""
    if not questions and not job.get("description"):
        return None

    q_list = [
        {"name": q["name"], "label": q["label"], "options": q.get("options", [])[:15]}
        for q in questions
    ]
    system_prompt = (
        "You are an autonomous job application assistant personalizing an entire application packet. "
        "Ground every word strictly in the candidate's real resume and profile. Never invent credentials. "
        "Respond strictly as JSON with keys:\n"
        "- cover_letter: tailored 3-paragraph cover letter (180-230 words)\n"
        "- recruiter_note: crisp 2-sentence LinkedIn/email intro message to the hiring team\n"
        "- answers: object mapping each question's `name` to a personalized, ready-to-submit answer "
        "(if `options` is non-empty, pick the single best exact option from `options`)."
    )
    user_prompt = (
        f"TARGET ROLE: {job.get('title')} at {job.get('company')} ({job.get('location')})\n"
        f"MATCHED SKILLS: {', '.join(matched_skills[:12])}\n"
        f"JOB DESCRIPTION:\n{(job.get('description') or '')[:2200]}\n\n"
        f"CANDIDATE PROFILE:\n{json.dumps({k: v for k, v in profile.items() if k != 'custom_qa'}, ensure_ascii=False)[:1000]}\n"
        f"CANDIDATE RESUME TEXT:\n{(parsed_resume.get('plain_text') or '')[:2200]}\n\n"
        f"CUSTOM QUESTIONS TO ANSWER:\n{json.dumps(q_list, ensure_ascii=False)}"
    )
    raw = call_llm(connections, system_prompt, user_prompt, max_tokens=1600)
    return _extract_json_block(raw or "")


def generate_cover_letter(
    connections: dict[str, Any],
    parsed_resume: dict[str, Any],
    profile: dict[str, Any],
    job: dict[str, Any],
    matched_skills: list[str],
) -> str:
    name = profile.get("full_name") or parsed_resume.get("full_name") or "Applicant"
    skills_str = ", ".join(matched_skills[:8]) or ", ".join(parsed_resume.get("skills", [])[:8])

    llm_out = call_llm(
        connections,
        "You write concise, authentic, tailored 3-paragraph cover letters grounded strictly in the candidate's real resume. Never invent skills or companies.",
        (
            f"Candidate: {name}\n"
            f"Resume summary: {parsed_resume.get('summary') or parsed_resume.get('plain_text', '')[:1200]}\n"
            f"Matched skills: {skills_str}\n"
            f"Target Company: {job.get('company')}\n"
            f"Target Role: {job.get('title')}\n"
            f"Job Description excerpt: {(job.get('description') or '')[:1500]}\n\n"
            "Write a crisp, human-sounding cover letter (180-230 words)."
        ),
        max_tokens=500,
    )
    if llm_out:
        return llm_out

    return (
        f"Dear {job.get('company', 'Hiring')} Team,\n\n"
        f"I am excited to apply for the {job.get('title', 'Software Engineer')} role at {job.get('company', 'your company')}. "
        f"With {profile.get('years_experience') or 'several'} years of hands-on experience, my background in {skills_str or 'software engineering'} "
        f"directly aligns with what your team is building.\n\n"
        f"{parsed_resume.get('summary') or 'In my recent roles, I have designed reliable production systems, shipped user-facing features, and collaborated closely across engineering and product teams.'}\n\n"
        f"Thank you for your time and consideration. I look forward to discussing how I can contribute to {job.get('company', 'your team')}.\n\n"
        f"Best regards,\n{name}"
    )


def generate_recruiter_note(
    parsed_resume: dict[str, Any],
    profile: dict[str, Any],
    job: dict[str, Any],
    matched_skills: list[str],
) -> str:
    name = profile.get("full_name") or parsed_resume.get("full_name") or "Candidate"
    top_skills = ", ".join(matched_skills[:4]) or ", ".join(parsed_resume.get("skills", [])[:4]) or "software engineering"
    return (
        f"Hi {job.get('company', 'Hiring')} team — I just applied for the {job.get('title', 'role')} opening. "
        f"With {profile.get('years_experience') or '4'} years of hands-on experience in {top_skills}, "
        f"I'd love to connect and share how my work aligns with your roadmap. Best, {name}"
    )


def draft_screening_answer(
    question_label: str,
    connections: dict[str, Any],
    parsed_resume: dict[str, Any],
    profile: dict[str, Any],
    job: dict[str, Any],
    matched_skills: list[str] | None = None,
) -> tuple[str, str]:
    """Return (answer, source_tag) for a custom screening question."""
    q = question_label.lower()
    custom_qa = profile.get("custom_qa") or {}
    skills_str = ", ".join((matched_skills or parsed_resume.get("skills") or [])[:5]) or "full-stack engineering"

    if any(k in q for k in ("authorized", "authorization", "legally", "eligible to work")):
        return (profile.get("work_authorization") or "Yes, authorized to work.", "profile")
    if any(k in q for k in ("sponsor", "visa", "h1b", "h-1b")):
        return (profile.get("requires_sponsorship") or "No", "profile")
    if any(k in q for k in ("salary", "compensation", "pay", "expected rate")):
        return (profile.get("salary_expectation") or "Open / competitive based on total compensation", "profile")
    if any(k in q for k in ("notice", "start date", "when can you start", "earliest")):
        return (profile.get("notice_period") or custom_qa.get("start_date") or "2 weeks", "profile")
    if any(k in q for k in ("relocat", "commute", "onsite", "hybrid")):
        return (custom_qa.get("relocation") or "Open to remote or discussing relocation.", "profile")
    if any(k in q for k in ("years of experience", "how many years")):
        return (str(profile.get("years_experience") or "3"), "profile")
    if any(k in q for k in ("why", "interest", "excited", "about this role", "about us")):
        return (
            f"I'm excited about {job.get('company', 'your team')} and the {job.get('title', 'role')} opportunity because my production experience with {skills_str} maps directly to your engineering goals.",
            "tailored-template",
        )
    if any(k in q for k in ("project", "challenge", "proud", "built", "architecture", "tell us about", "describe")):
        return (
            f"In my recent work, I built and scaled production systems using {skills_str}, improving reliability and automating workflows. I'd be glad to walk through the architecture in detail.",
            "tailored-template",
        )

    return (
        f"Yes — my experience with {skills_str} and {profile.get('years_experience') or '3'}+ years in software engineering aligns closely with this requirement for the {job.get('title', 'role')} at {job.get('company', 'your company')}.",
        "tailored-template",
    )
