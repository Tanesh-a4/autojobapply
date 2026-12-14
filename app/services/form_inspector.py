"""ATS application form inspector & field pre-filler."""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any

from lxml import html as lxml_html

from app.services.llm_client import (
    ai_personalize_outreach_and_answers,
    draft_screening_answer,
    generate_cover_letter,
    generate_recruiter_note,
)


def _split_name(full_name: str) -> tuple[str, str]:
    parts = (full_name or "").strip().split()
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def _map_standard_field(
    label: str,
    name_attr: str,
    field_type: str,
    profile: dict[str, Any],
    parsed_resume: dict[str, Any],
    cover_letter: str,
    connections: dict[str, Any],
    job: dict[str, Any],
) -> tuple[str, str]:
    """Return (prefilled_value, confidence_tag)."""
    key = f"{label} {name_attr}".lower()
    full_name = profile.get("full_name") or parsed_resume.get("full_name") or ""
    first_name, last_name = _split_name(full_name)
    email = profile.get("email") or parsed_resume.get("email") or ""
    phone = profile.get("phone") or parsed_resume.get("phone") or ""
    location = profile.get("location") or parsed_resume.get("location") or ""
    linkedin = profile.get("linkedin_url") or parsed_resume.get("linkedin_url") or ""
    github = profile.get("github_url") or parsed_resume.get("github_url") or ""
    portfolio = profile.get("portfolio_url") or parsed_resume.get("portfolio_url") or ""

    if field_type == "file" or "resume" in key or "cv" in key:
        return ("Tailored Resume PDF / .tex attached", "auto-mapped")
    if "first" in key and "name" in key:
        return (first_name, "auto-mapped" if first_name else "needs-review")
    if "last" in key and "name" in key:
        return (last_name, "auto-mapped" if last_name else "needs-review")
    if "full" in key and "name" in key or key.strip() in ("name", "your name"):
        return (full_name, "auto-mapped" if full_name else "needs-review")
    if "email" in key or field_type == "email":
        return (email, "auto-mapped" if email else "needs-review")
    if "phone" in key or "mobile" in key or field_type == "tel":
        return (phone, "auto-mapped" if phone else "needs-review")
    if "linkedin" in key:
        return (linkedin, "auto-mapped" if linkedin else "needs-review")
    if "github" in key:
        return (github, "auto-mapped" if github else "needs-review")
    if any(w in key for w in ("portfolio", "website", "personal site", "blog", "url")):
        val = portfolio or github or linkedin
        return (val, "auto-mapped" if val else "needs-review")
    if any(w in key for w in ("location", "city", "address", "country")):
        return (location, "auto-mapped" if location else "needs-review")
    if "cover letter" in key or "cover_letter" in key:
        return (cover_letter, "ai-drafted" if connections.get("llm_provider") != "none" else "template")
    if any(w in key for w in ("gender", "sex")):
        return (profile.get("gender_eeo") or "Decline to self-identify", "profile")
    if "veteran" in key:
        return (profile.get("veteran_eeo") or "I am not a protected veteran", "profile")
    if "disability" in key or "disabled" in key:
        return (profile.get("disability_eeo") or "I do not wish to answer", "profile")

    return draft_screening_answer(label or name_attr, connections, parsed_resume, profile, job)


def _fetch_greenhouse_questions(board: str, job_id: str) -> list[dict[str, Any]]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}?questions=true"
    req = urllib.request.Request(url, headers={"User-Agent": "AutoJobApply/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    fields: list[dict[str, Any]] = []
    for q in data.get("questions") or []:
        label = q.get("label") or "Question"
        required = bool(q.get("required"))
        for sub in q.get("fields") or []:
            ftype = sub.get("type") or "input_text"
            vals = [v.get("label", "") for v in (sub.get("values") or []) if v.get("label")]
            fields.append(
                {
                    "name": sub.get("name") or label.lower().replace(" ", "_"),
                    "label": label,
                    "type": ftype,
                    "required": required,
                    "options": vals[:25],
                }
            )
    return fields


def _inspect_html_form(apply_url: str) -> list[dict[str, Any]]:
    req = urllib.request.Request(
        apply_url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AutoJobApply/1.0"},
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    doc = lxml_html.fromstring(raw)
    labels_by_for = {}
    for lbl in doc.xpath("//label[@for]"):
        labels_by_for[lbl.get("for")] = re.sub(r"\s+", " ", lbl.text_content()).strip()

    fields: list[dict[str, Any]] = []
    seen: set[str] = set()
    for el in doc.xpath("//form//input | //form//textarea | //form//select"):
        tag = el.tag.lower()
        ftype = (el.get("type") or ("textarea" if tag == "textarea" else "select" if tag == "select" else "text")).lower()
        if ftype in ("hidden", "submit", "button", "reset", "image"):
            continue
        name = el.get("name") or el.get("id") or ""
        eid = el.get("id") or ""
        lbl = labels_by_for.get(eid) or el.get("aria-label") or el.get("placeholder") or name or "Field"
        lbl = re.sub(r"\s+", " ", lbl).strip()
        dedup = f"{name}:{lbl}".lower()
        if dedup in seen:
            continue
        seen.add(dedup)
        options = []
        if tag == "select":
            options = [re.sub(r"\s+", " ", o.text_content()).strip() for o in el.xpath("./option") if o.text_content().strip()]
        fields.append(
            {
                "name": name or lbl.lower().replace(" ", "_"),
                "label": lbl,
                "type": ftype,
                "required": el.get("required") is not None or "*" in lbl,
                "options": options[:25],
            }
        )
    return fields


DEFAULT_STANDARD_FIELDS: list[dict[str, Any]] = [
    {"name": "full_name", "label": "Full Name", "type": "text", "required": True, "options": []},
    {"name": "email", "label": "Email Address", "type": "email", "required": True, "options": []},
    {"name": "phone", "label": "Phone Number", "type": "tel", "required": True, "options": []},
    {"name": "location", "label": "Current Location", "type": "text", "required": False, "options": []},
    {"name": "linkedin", "label": "LinkedIn Profile", "type": "url", "required": False, "options": []},
    {"name": "github", "label": "GitHub / Portfolio URL", "type": "url", "required": False, "options": []},
    {"name": "resume", "label": "Resume Upload", "type": "file", "required": True, "options": []},
    {"name": "work_authorization", "label": "Are you legally authorized to work in this location?", "type": "text", "required": True, "options": []},
    {"name": "sponsorship", "label": "Will you now or in the future require visa sponsorship?", "type": "text", "required": True, "options": []},
    {"name": "why_company", "label": "Why are you interested in this role?", "type": "textarea", "required": False, "options": []},
    {"name": "cover_letter", "label": "Cover Letter", "type": "textarea", "required": False, "options": []},
]


def inspect_and_prefill_form(
    job: dict[str, Any],
    profile: dict[str, Any],
    parsed_resume: dict[str, Any],
    cover_letter: str,
    connections: dict[str, Any],
    matched_skills: list[str] | None = None,
) -> dict[str, Any]:
    """Discover real application form fields (or standard ATS schema) and personalize every answer."""
    fields: list[dict[str, Any]] = []
    inspection_source = "standard_ats_schema"

    if job.get("ats_type") == "greenhouse" and job.get("ats_board") and job.get("ats_job_id"):
        try:
            fields = _fetch_greenhouse_questions(job["ats_board"], job["ats_job_id"])
            if fields:
                inspection_source = "greenhouse_api"
        except Exception:
            fields = []

    if not fields and job.get("apply_url"):
        try:
            html_fields = _inspect_html_form(job["apply_url"])
            if len(html_fields) >= 2:
                fields = html_fields
                inspection_source = "live_html_form"
        except Exception:
            pass

    if not fields:
        fields = [dict(f) for f in DEFAULT_STANDARD_FIELDS]

    matched = matched_skills or []
    filled_answers: dict[str, str] = {}
    enriched_fields: list[dict[str, Any]] = []
    custom_questions_for_ai: list[dict[str, Any]] = []

    # First pass: map deterministic identity/profile fields & identify custom questions for AI
    prelim: list[tuple[dict[str, Any], str, str]] = []
    for f in fields:
        val, confidence = _map_standard_field(
            f.get("label", ""),
            f.get("name", ""),
            f.get("type", "text"),
            profile,
            parsed_resume,
            cover_letter,
            connections,
            job,
        )
        prelim.append((f, val, confidence))
        if confidence not in ("auto-mapped", "profile"):
            custom_questions_for_ai.append(f)

    # Second pass: if an LLM is connected, personalize cover letter, recruiter note, and ALL custom questions in one call
    ai_bundle = None
    if (connections.get("llm_provider") or "none").lower() != "none":
        ai_bundle = ai_personalize_outreach_and_answers(
            connections=connections,
            parsed_resume=parsed_resume,
            profile=profile,
            job=job,
            matched_skills=matched,
            questions=custom_questions_for_ai,
        )

    final_cover_letter = (ai_bundle or {}).get("cover_letter") or cover_letter
    if not final_cover_letter:
        final_cover_letter = generate_cover_letter(connections, parsed_resume, profile, job, matched)

    recruiter_note = (ai_bundle or {}).get("recruiter_note") or generate_recruiter_note(
        parsed_resume, profile, job, matched
    )
    ai_answers = (ai_bundle or {}).get("answers") or {}

    for f, val, confidence in prelim:
        key = f["name"]
        label_low = f.get("label", "").lower()
        if "cover letter" in label_low or "cover_letter" in key.lower():
            val = final_cover_letter
            confidence = "ai-personalized" if ai_bundle else "tailored-template"
        elif key in ai_answers and str(ai_answers[key]).strip():
            val = str(ai_answers[key]).strip()
            confidence = "ai-personalized"
        elif confidence == "tailored-template":
            val, confidence = draft_screening_answer(
                f.get("label", "") or key, connections, parsed_resume, profile, job, matched_skills=matched
            )

        options = f.get("options") or []
        if options and val:
            val_low = val.lower()
            matched_opt = next((opt for opt in options if opt.lower() == val_low or val_low in opt.lower()), None)
            if not matched_opt and any(k in val_low for k in ("no", "not")):
                matched_opt = next((opt for opt in options if opt.lower().startswith("no")), None)
            elif not matched_opt and any(k in val_low for k in ("yes", "authorized")):
                matched_opt = next((opt for opt in options if opt.lower().startswith("yes")), None)
            if matched_opt:
                val = matched_opt

        filled_answers[key] = val
        enriched_fields.append({**f, "value": val, "confidence": confidence})

    return {
        "inspection_source": inspection_source,
        "form_fields": enriched_fields,
        "filled_answers": filled_answers,
        "cover_letter": final_cover_letter,
        "recruiter_note": recruiter_note,
        "used_ai": bool(ai_bundle),
    }


def build_autofill_bookmarklet(filled_answers: dict[str, str], profile: dict[str, Any]) -> str:
    """Build a self-contained JS bookmarklet string that autofills matching inputs on any external page."""
    payload = {
        "name": profile.get("full_name") or "",
        "first": _split_name(profile.get("full_name") or "")[0],
        "last": _split_name(profile.get("full_name") or "")[1],
        "email": profile.get("email") or "",
        "phone": profile.get("phone") or "",
        "linkedin": profile.get("linkedin_url") or "",
        "github": profile.get("github_url") or "",
        "portfolio": profile.get("portfolio_url") or "",
        "location": profile.get("location") or "",
        "answers": filled_answers,
    }
    data_json = json.dumps(payload).replace("</", "<\\/")
    js = (
        f"javascript:(()=>{{const d={data_json};"
        "const set=(el,v)=>{if(!v)return;el.focus();el.value=v;"
        "el.dispatchEvent(new Event('input',{bubbles:true}));"
        "el.dispatchEvent(new Event('change',{bubbles:true}));};"
        "let n=0;document.querySelectorAll('input,textarea,select').forEach(el=>{"
        "if(el.type==='hidden'||el.type==='file'||el.type==='submit')return;"
        "const k=((el.name||'')+' '+(el.id||'')+' '+(el.placeholder||'')+' '+(el.getAttribute('aria-label')||'')).toLowerCase();"
        "let v=d.answers[el.name]||d.answers[el.id]||'';"
        "if(!v){if(k.includes('first'))v=d.first;else if(k.includes('last'))v=d.last;"
        "else if(k.includes('name'))v=d.name;else if(k.includes('email')||el.type==='email')v=d.email;"
        "else if(k.includes('phone')||el.type==='tel')v=d.phone;else if(k.includes('linkedin'))v=d.linkedin;"
        "else if(k.includes('github'))v=d.github;else if(k.includes('website')||k.includes('portfolio'))v=d.portfolio;"
        "else if(k.includes('location')||k.includes('city'))v=d.location;}"
        "if(v){set(el,v);n++;}});"
        "alert('AutoJobApply filled '+n+' field(s)!');})();"
    )
    return js
