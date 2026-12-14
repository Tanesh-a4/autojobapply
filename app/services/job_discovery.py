"""Multi-source job discovery, URL importer, ATS detector, and resume match scorer."""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from lxml import html as lxml_html

from app.services.latex_engine import KNOWN_SKILLS

USER_AGENT = "AutoJobApply/1.0 (+https://localhost)"


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    try:
        doc = lxml_html.fromstring(raw)
        text = doc.text_content()
    except Exception:
        text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _http_get_json(url: str, timeout: int = 12) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _http_get_text(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AutoJobApply/1.0",
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def detect_ats(url: str) -> tuple[str, str, str]:
    """Return (ats_type, board_slug, job_id) parsed from a URL when recognizable."""
    u = url or ""
    low = u.lower()

    # Greenhouse: boards.greenhouse.io/<board>/jobs/<id> or job-boards.greenhouse.io/<board>/jobs/<id>
    m = re.search(r"(?:boards|job-boards)\.greenhouse\.io/([^/?#]+)/jobs/(\d+)", u, re.I)
    if m:
        return "greenhouse", m.group(1), m.group(2)
    m_gh_param = re.search(r"gh_jid=(\d+)", u, re.I)
    if "greenhouse.io" in low or m_gh_param:
        return "greenhouse", "", (m_gh_param.group(1) if m_gh_param else "")

    # Lever: jobs.lever.co/<company>/<uuid>
    m = re.search(r"jobs\.lever\.co/([^/?#]+)/([a-zA-Z0-9-]+)", u, re.I)
    if m:
        return "lever", m.group(1), m.group(2)

    # Ashby: jobs.ashbyhq.com/<company>/<uuid>
    m = re.search(r"jobs\.ashbyhq\.com/([^/?#]+)/([a-zA-Z0-9-]+)", u, re.I)
    if m:
        return "ashby", m.group(1), m.group(2)

    if "myworkdayjobs.com" in low or "workday" in low:
        return "workday", "", ""
    if "linkedin.com/jobs" in low:
        return "linkedin", "", ""
    if "indeed.com" in low:
        return "indeed", "", ""
    if "wellfound.com" in low or "angel.co" in low:
        return "wellfound", "", ""
    return "generic", "", ""


def _fetch_remotive(query: str, limit: int = 20) -> list[dict[str, Any]]:
    url = "https://remotive.com/api/remote-jobs"
    if query:
        url += "?" + urllib.parse.urlencode({"search": query, "limit": limit})
    data = _http_get_json(url)
    out = []
    for item in (data.get("jobs") or [])[:limit]:
        job_url = item.get("url") or ""
        ats_type, board, jid = detect_ats(job_url)
        out.append(
            {
                "external_id": f"remotive:{item.get('id')}",
                "source": "remotive",
                "company": item.get("company_name") or "Unknown",
                "title": item.get("title") or "Untitled Role",
                "location": item.get("candidate_required_location") or "Remote",
                "remote_type": "Remote",
                "salary": item.get("salary") or "",
                "url": job_url,
                "apply_url": job_url,
                "ats_type": ats_type,
                "ats_board": board,
                "ats_job_id": jid,
                "description": _strip_html(item.get("description") or ""),
                "tags": item.get("tags") or [],
            }
        )
    return out


def _fetch_remoteok(query: str, limit: int = 20) -> list[dict[str, Any]]:
    data = _http_get_json("https://remoteok.com/api")
    q_terms = [t for t in query.lower().split() if len(t) > 1]
    out = []
    for item in data:
        if not isinstance(item, dict) or not item.get("position"):
            continue
        blob = f"{item.get('position', '')} {item.get('company', '')} {' '.join(item.get('tags') or [])}".lower()
        if q_terms and not any(t in blob for t in q_terms):
            continue
        job_url = item.get("apply_url") or item.get("url") or ""
        if job_url.startswith("/"):
            job_url = "https://remoteok.com" + job_url
        ats_type, board, jid = detect_ats(job_url)
        sal = ""
        if item.get("salary_min") or item.get("salary_max"):
            sal = f"${item.get('salary_min', '')} - ${item.get('salary_max', '')}".strip(" -$")
        out.append(
            {
                "external_id": f"remoteok:{item.get('id') or hashlib.md5(job_url.encode()).hexdigest()[:10]}",
                "source": "remoteok",
                "company": item.get("company") or "Unknown",
                "title": item.get("position") or "Untitled Role",
                "location": item.get("location") or "Remote",
                "remote_type": "Remote",
                "salary": sal,
                "url": item.get("url") or job_url,
                "apply_url": job_url,
                "ats_type": ats_type,
                "ats_board": board,
                "ats_job_id": jid,
                "description": _strip_html(item.get("description") or ""),
                "tags": item.get("tags") or [],
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_arbeitnow(query: str, limit: int = 20) -> list[dict[str, Any]]:
    data = _http_get_json("https://www.arbeitnow.com/api/job-board-api")
    q_terms = [t for t in query.lower().split() if len(t) > 1]
    out = []
    for item in data.get("data") or []:
        blob = f"{item.get('title', '')} {item.get('company_name', '')} {' '.join(item.get('tags') or [])}".lower()
        if q_terms and not any(t in blob for t in q_terms):
            continue
        job_url = item.get("url") or ""
        ats_type, board, jid = detect_ats(job_url)
        out.append(
            {
                "external_id": f"arbeitnow:{item.get('slug') or hashlib.md5(job_url.encode()).hexdigest()[:10]}",
                "source": "arbeitnow",
                "company": item.get("company_name") or "Unknown",
                "title": item.get("title") or "Untitled Role",
                "location": item.get("location") or ("Remote" if item.get("remote") else "Onsite"),
                "remote_type": "Remote" if item.get("remote") else "Hybrid/Onsite",
                "salary": "",
                "url": job_url,
                "apply_url": job_url,
                "ats_type": ats_type,
                "ats_board": board,
                "ats_job_id": jid,
                "description": _strip_html(item.get("description") or ""),
                "tags": item.get("tags") or [],
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_jobicy(query: str, limit: int = 20) -> list[dict[str, Any]]:
    params = {"count": min(limit, 50)}
    if query:
        params["tag"] = query.split()[0]
    url = "https://jobicy.com/api/v2/remote-jobs?" + urllib.parse.urlencode(params)
    data = _http_get_json(url)
    out = []
    for item in (data.get("jobs") or [])[:limit]:
        job_url = item.get("url") or ""
        ats_type, board, jid = detect_ats(job_url)
        sal = ""
        if item.get("annualSalaryMin") or item.get("annualSalaryMax"):
            sal = f"{item.get('salaryCurrency', '$')}{item.get('annualSalaryMin', '')}-{item.get('annualSalaryMax', '')}"
        out.append(
            {
                "external_id": f"jobicy:{item.get('id')}",
                "source": "jobicy",
                "company": item.get("companyName") or "Unknown",
                "title": item.get("jobTitle") or "Untitled Role",
                "location": item.get("jobGeo") or "Remote",
                "remote_type": "Remote",
                "salary": sal,
                "url": job_url,
                "apply_url": job_url,
                "ats_type": ats_type,
                "ats_board": board,
                "ats_job_id": jid,
                "description": _strip_html(item.get("jobDescription") or item.get("jobExcerpt") or ""),
                "tags": item.get("jobIndustry") or [],
            }
        )
    return out


def _fetch_themuse(query: str, limit: int = 20) -> list[dict[str, Any]]:
    url = "https://www.themuse.com/api/public/jobs?page=1&descending=true"
    data = _http_get_json(url)
    q_terms = [t for t in query.lower().split() if len(t) > 1]
    out = []
    for item in data.get("results") or []:
        title = item.get("name") or ""
        company = (item.get("company") or {}).get("name") or "Unknown"
        desc = _strip_html(item.get("contents") or "")
        blob = f"{title} {company} {desc[:500]}".lower()
        if q_terms and not any(t in blob for t in q_terms):
            continue
        refs = item.get("refs") or {}
        job_url = refs.get("landing_page") or ""
        locs = ", ".join(loc.get("name", "") for loc in (item.get("locations") or []) if loc.get("name")) or "Flexible"
        ats_type, board, jid = detect_ats(job_url)
        out.append(
            {
                "external_id": f"themuse:{item.get('id')}",
                "source": "themuse",
                "company": company,
                "title": title,
                "location": locs,
                "remote_type": "Remote" if "remote" in locs.lower() else "Hybrid/Onsite",
                "salary": "",
                "url": job_url,
                "apply_url": job_url,
                "ats_type": ats_type,
                "ats_board": board,
                "ats_job_id": jid,
                "description": desc,
                "tags": [c.get("name", "") for c in (item.get("categories") or []) if c.get("name")],
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_greenhouse_board(slug: str, query: str, limit: int = 12) -> list[dict[str, Any]]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{urllib.parse.quote(slug)}/jobs?content=true"
    data = _http_get_json(url)
    q_terms = [t for t in query.lower().split() if len(t) > 1]
    out = []
    for item in data.get("jobs") or []:
        title = item.get("title") or ""
        desc = _strip_html(item.get("content") or "")
        loc = (item.get("location") or {}).get("name") or "Unknown"
        blob = f"{title} {loc} {desc[:400]}".lower()
        if q_terms and not any(t in blob for t in q_terms):
            continue
        job_url = item.get("absolute_url") or f"https://boards.greenhouse.io/{slug}/jobs/{item.get('id')}"
        jid = str(item.get("id") or "")
        out.append(
            {
                "external_id": f"greenhouse:{slug}:{jid}",
                "source": f"greenhouse:{slug}",
                "company": slug.replace("-", " ").title(),
                "title": title,
                "location": loc,
                "remote_type": "Remote" if "remote" in loc.lower() else "Hybrid/Onsite",
                "salary": "",
                "url": job_url,
                "apply_url": job_url,
                "ats_type": "greenhouse",
                "ats_board": slug,
                "ats_job_id": jid,
                "description": desc,
                "tags": [d.get("name", "") for d in (item.get("departments") or []) if d.get("name")],
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_lever_board(slug: str, query: str, limit: int = 12) -> list[dict[str, Any]]:
    url = f"https://api.lever.co/v0/postings/{urllib.parse.quote(slug)}?mode=json"
    data = _http_get_json(url)
    if not isinstance(data, list):
        return []
    q_terms = [t for t in query.lower().split() if len(t) > 1]
    out = []
    for item in data:
        title = item.get("text") or ""
        cats = item.get("categories") or {}
        loc = cats.get("location") or "Unknown"
        desc = _strip_html(item.get("description") or item.get("descriptionPlain") or "")
        blob = f"{title} {loc} {cats.get('team', '')} {desc[:400]}".lower()
        if q_terms and not any(t in blob for t in q_terms):
            continue
        job_url = item.get("hostedUrl") or ""
        apply_url = item.get("applyUrl") or job_url
        jid = str(item.get("id") or "")
        out.append(
            {
                "external_id": f"lever:{slug}:{jid}",
                "source": f"lever:{slug}",
                "company": slug.replace("-", " ").title(),
                "title": title,
                "location": loc,
                "remote_type": "Remote" if "remote" in f"{loc} {item.get('workplaceType', '')}".lower() else "Hybrid/Onsite",
                "salary": "",
                "url": job_url,
                "apply_url": apply_url,
                "ats_type": "lever",
                "ats_board": slug,
                "ats_job_id": jid,
                "description": desc,
                "tags": [t for t in [cats.get("team"), cats.get("department")] if t],
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_ashby_board(slug: str, query: str, limit: int = 12) -> list[dict[str, Any]]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{urllib.parse.quote(slug)}"
    data = _http_get_json(url)
    q_terms = [t for t in query.lower().split() if len(t) > 1]
    out = []
    for item in data.get("jobs") or []:
        title = item.get("title") or ""
        loc = item.get("location") or "Remote"
        desc = _strip_html(item.get("descriptionHtml") or item.get("descriptionPlain") or "")
        blob = f"{title} {loc} {item.get('department', '')} {desc[:400]}".lower()
        if q_terms and not any(t in blob for t in q_terms):
            continue
        job_url = item.get("jobUrl") or item.get("applyUrl") or ""
        apply_url = item.get("applyUrl") or job_url
        jid = str(item.get("id") or hashlib.md5(job_url.encode()).hexdigest()[:10])
        out.append(
            {
                "external_id": f"ashby:{slug}:{jid}",
                "source": f"ashby:{slug}",
                "company": slug.replace("-", " ").title(),
                "title": title,
                "location": loc,
                "remote_type": "Remote" if item.get("isRemote") or "remote" in loc.lower() else "Hybrid/Onsite",
                "salary": "",
                "url": job_url,
                "apply_url": apply_url,
                "ats_type": "ashby",
                "ats_board": slug,
                "ats_job_id": jid,
                "description": desc,
                "tags": [t for t in [item.get("department"), item.get("team")] if t],
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_hn_jobs(query: str, limit: int = 12) -> list[dict[str, Any]]:
    url = "https://hn.algolia.com/api/v1/search_by_date?tags=job&hitsPerPage=30"
    data = _http_get_json(url)
    q_terms = [t for t in query.lower().split() if len(t) > 1]
    out = []
    for item in data.get("hits") or []:
        title = item.get("title") or ""
        story_text = _strip_html(item.get("story_text") or "")
        blob = f"{title} {story_text}".lower()
        if q_terms and not any(t in blob for t in q_terms):
            continue
        job_url = item.get("url") or f"https://news.ycombinator.com/item?id={item.get('objectID')}"
        company = title.split(" is hiring")[0].split(" Is Hiring")[0].strip()[:60] or "YC Startup"
        ats_type, board, jid = detect_ats(job_url)
        out.append(
            {
                "external_id": f"hn:{item.get('objectID')}",
                "source": "hn_jobs",
                "company": company,
                "title": title[:140],
                "location": "Remote / Startup Hub",
                "remote_type": "Remote" if "remote" in blob else "Hybrid/Onsite",
                "salary": "",
                "url": job_url,
                "apply_url": job_url,
                "ats_type": ats_type,
                "ats_board": board,
                "ats_job_id": jid,
                "description": story_text or title,
                "tags": ["YC", "HackerNews"],
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_rss_feed(feed_url: str, source_label: str, query: str, limit: int = 12) -> list[dict[str, Any]]:
    xml_text = _http_get_text(feed_url, timeout=12)
    root = ET.fromstring(xml_text)
    q_terms = [t for t in query.lower().split() if len(t) > 1]
    items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    out = []
    for item in items:
        title_el = item.find("title") or item.find("{http://www.w3.org/2005/Atom}title")
        link_el = item.find("link") or item.find("{http://www.w3.org/2005/Atom}link")
        desc_el = (
            item.find("description")
            or item.find("{http://www.w3.org/2005/Atom}summary")
            or item.find("{http://www.w3.org/2005/Atom}content")
        )
        title = (title_el.text if title_el is not None else "") or "Untitled Role"
        link = ""
        if link_el is not None:
            link = link_el.text or link_el.get("href") or ""
        desc = _strip_html((desc_el.text if desc_el is not None else "") or "")
        blob = f"{title} {desc[:400]}".lower()
        if q_terms and not any(t in blob for t in q_terms):
            continue
        company = title.split(":", 1)[0].strip() if ":" in title else source_label.title()
        role_title = title.split(":", 1)[1].strip() if ":" in title else title
        ats_type, board, jid = detect_ats(link)
        out.append(
            {
                "external_id": f"{source_label}:{hashlib.md5((link or title).encode()).hexdigest()[:12]}",
                "source": source_label,
                "company": company[:80],
                "title": role_title[:150],
                "location": "Remote" if "remote" in blob else "See listing",
                "remote_type": "Remote" if "remote" in blob else "Hybrid/Onsite",
                "salary": "",
                "url": link,
                "apply_url": link,
                "ats_type": ats_type,
                "ats_board": board,
                "ats_job_id": jid,
                "description": desc,
                "tags": [],
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_himalayas(query: str, limit: int = 20) -> list[dict[str, Any]]:
    data = _http_get_json(f"https://himalayas.app/jobs/api?limit={min(limit * 2, 50)}")
    q_terms = [t for t in query.lower().split() if len(t) > 1]
    out = []
    for item in data.get("jobs") or []:
        title = item.get("title") or "Untitled Role"
        company = item.get("companyName") or "Unknown"
        desc = _strip_html(item.get("description") or item.get("excerpt") or "")
        cats = item.get("categories") or []
        blob = f"{title} {company} {' '.join(cats)} {desc[:400]}".lower()
        if q_terms and not any(t in blob for t in q_terms):
            continue
        job_url = item.get("applicationLink") or item.get("guid") or ""
        ats_type, board, jid = detect_ats(job_url)
        locs = ", ".join(item.get("locationRestrictions") or []) or "Remote"
        sal = ""
        if item.get("minSalary") or item.get("maxSalary"):
            cur = item.get("currency") or "$"
            sal = f"{cur}{item.get('minSalary', '')}-{item.get('maxSalary', '')}".strip("-")
        out.append(
            {
                "external_id": f"himalayas:{hashlib.md5((item.get('guid') or job_url or title).encode()).hexdigest()[:12]}",
                "source": "himalayas",
                "company": company,
                "title": title,
                "location": locs,
                "remote_type": "Remote",
                "salary": sal,
                "url": item.get("guid") or job_url,
                "apply_url": job_url,
                "ats_type": ats_type,
                "ats_board": board,
                "ats_job_id": jid,
                "description": desc,
                "tags": cats,
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_smartrecruiters_board(slug: str, query: str, limit: int = 12) -> list[dict[str, Any]]:
    url = f"https://api.smartrecruiters.com/v1/companies/{urllib.parse.quote(slug)}/postings?limit=50"
    data = _http_get_json(url)
    q_terms = [t for t in query.lower().split() if len(t) > 1]
    out = []
    for item in data.get("content") or []:
        title = item.get("name") or ""
        loc_obj = item.get("location") or {}
        loc = ", ".join(p for p in [loc_obj.get("city"), loc_obj.get("country")] if p) or "See listing"
        dept = (item.get("department") or {}).get("label") or ""
        blob = f"{title} {loc} {dept}".lower()
        if q_terms and not any(t in blob for t in q_terms):
            continue
        jid = str(item.get("id") or "")
        job_url = f"https://jobs.smartrecruiters.com/{slug}/{jid}"
        out.append(
            {
                "external_id": f"smartrecruiters:{slug}:{jid}",
                "source": f"smartrecruiters:{slug}",
                "company": (item.get("company") or {}).get("name") or slug,
                "title": title,
                "location": loc,
                "remote_type": "Remote" if loc_obj.get("remote") or "remote" in loc.lower() else "Hybrid/Onsite",
                "salary": "",
                "url": job_url,
                "apply_url": job_url,
                "ats_type": "generic",
                "ats_board": slug,
                "ats_job_id": jid,
                "description": f"{title} at {slug} ({dept}) in {loc}.",
                "tags": [dept] if dept else [],
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_workable_board(slug: str, query: str, limit: int = 12) -> list[dict[str, Any]]:
    url = f"https://apply.workable.com/api/v3/accounts/{urllib.parse.quote(slug)}/jobs"
    payload = json.dumps({"query": query, "limit": limit}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    out = []
    for item in (data.get("results") or [])[:limit]:
        shortcode = item.get("shortcode") or ""
        job_url = f"https://apply.workable.com/{slug}/j/{shortcode}/"
        loc = ", ".join(p for p in [item.get("city"), item.get("country")] if p) or ("Remote" if item.get("remote") else "Onsite")
        out.append(
            {
                "external_id": f"workable:{slug}:{shortcode}",
                "source": f"workable:{slug}",
                "company": slug.replace("-", " ").title(),
                "title": item.get("title") or "Untitled Role",
                "location": loc,
                "remote_type": "Remote" if item.get("remote") else "Hybrid/Onsite",
                "salary": "",
                "url": job_url,
                "apply_url": job_url,
                "ats_type": "generic",
                "ats_board": slug,
                "ats_job_id": shortcode,
                "description": f"{item.get('title', '')} — {item.get('department', '')} in {loc}.",
                "tags": [item.get("department")] if item.get("department") else [],
            }
        )
    return out


def _fetch_hiring_cafe_mcp(query: str, limit: int = 12) -> list[dict[str, Any]]:
    """Query Hiring.cafe's Streamable HTTP MCP search_jobs endpoint cleanly."""
    payload = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "search_jobs", "arguments": {"query": query or "Software Engineer", "limit": limit}},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://hiring.cafe/api/muse/mcp",
        data=payload,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    # Handle plain JSON or SSE `data: {...}`
    if "data:" in raw and not raw.lstrip().startswith("{"):
        lines = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:") and ln[5:].strip()]
        raw = lines[-1] if lines else "{}"
    data = json.loads(raw)
    if "error" in data:
        raise RuntimeError(str(data["error"]))
    result = data.get("result") or {}
    text_items = []
    for content in result.get("content") or []:
        if content.get("type") == "text":
            try:
                parsed = json.loads(content["text"])
                if isinstance(parsed, list):
                    text_items.extend(parsed)
                elif isinstance(parsed, dict):
                    text_items.extend(parsed.get("jobs") or parsed.get("results") or [])
            except Exception:
                pass
    out = []
    for item in text_items[:limit]:
        title = item.get("title") or item.get("job_title") or "Hiring.cafe Role"
        company = item.get("company") or item.get("company_name") or "Company"
        job_url = item.get("apply_url") or item.get("url") or "https://hiring.cafe"
        ats_type, board, jid = detect_ats(job_url)
        out.append(
            {
                "external_id": f"hiringcafe:{hashlib.md5((job_url + title).encode()).hexdigest()[:12]}",
                "source": "hiring_cafe",
                "company": company,
                "title": title,
                "location": item.get("location") or "Remote",
                "remote_type": "Remote" if "remote" in str(item.get("location", "")).lower() else "Hybrid/Onsite",
                "salary": str(item.get("salary") or ""),
                "url": job_url,
                "apply_url": job_url,
                "ats_type": ats_type,
                "ats_board": board,
                "ats_job_id": jid,
                "description": _strip_html(str(item.get("description") or title)),
                "tags": [],
            }
        )
    return out


def import_job_from_url(url: str) -> dict[str, Any]:
    """Fetch any job URL and extract title, company, location, description, and ATS metadata."""
    ats_type, board, jid = detect_ats(url)

    # Fast-path structured API if Greenhouse/Lever
    if ats_type == "greenhouse" and board and jid:
        try:
            data = _http_get_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{jid}?questions=true")
            return {
                "external_id": f"greenhouse:{board}:{jid}",
                "source": f"url:greenhouse:{board}",
                "company": board.replace("-", " ").title(),
                "title": data.get("title") or "Imported Greenhouse Role",
                "location": (data.get("location") or {}).get("name") or "Remote/Flexible",
                "remote_type": "Remote" if "remote" in str(data.get("location", "")).lower() else "Hybrid/Onsite",
                "salary": "",
                "url": url,
                "apply_url": url,
                "ats_type": "greenhouse",
                "ats_board": board,
                "ats_job_id": jid,
                "description": _strip_html(data.get("content") or ""),
                "tags": [],
            }
        except Exception:
            pass

    raw_html = _http_get_text(url, timeout=14)
    doc = lxml_html.fromstring(raw_html)

    title = ""
    company = ""
    location = ""
    description = ""

    # Try JSON-LD JobPosting schema
    for script in doc.xpath('//script[@type="application/ld+json"]/text()'):
        try:
            payload = json.loads(script)
            items = payload if isinstance(payload, list) else [payload]
            for obj in items:
                if isinstance(obj, dict) and obj.get("@type") == "JobPosting":
                    title = obj.get("title") or title
                    org = obj.get("hiringOrganization") or {}
                    if isinstance(org, dict):
                        company = org.get("name") or company
                    description = _strip_html(obj.get("description") or "") or description
                    job_loc = obj.get("jobLocation")
                    if isinstance(job_loc, dict):
                        addr = job_loc.get("address") or {}
                        location = addr.get("addressLocality") or addr.get("addressCountry") or location
        except Exception:
            continue

    if not title:
        og_title = doc.xpath('//meta[@property="og:title"]/@content')
        title_el = doc.xpath("//title/text()")
        title = (og_title[0] if og_title else (title_el[0] if title_el else "Imported Job")).strip()

    if not company:
        og_site = doc.xpath('//meta[@property="og:site_name"]/@content')
        parsed_host = urllib.parse.urlparse(url).netloc.replace("www.", "").split(".")[0]
        company = (og_site[0] if og_site else parsed_host).strip().title()

    if not description:
        for sel in ("//main", "//article", "//body"):
            nodes = doc.xpath(sel)
            if nodes:
                description = re.sub(r"\s+", " ", nodes[0].text_content()).strip()[:6000]
                break

    ext_id = hashlib.md5(url.encode("utf-8")).hexdigest()[:12]
    return {
        "external_id": f"url:{ext_id}",
        "source": "imported_url",
        "company": company or "External Company",
        "title": title[:160],
        "location": location or ("Remote" if "remote" in description.lower()[:500] else "See posting"),
        "remote_type": "Remote" if "remote" in f"{title} {location}".lower() else "Hybrid/Onsite",
        "salary": "",
        "url": url,
        "apply_url": url,
        "ats_type": ats_type,
        "ats_board": board,
        "ats_job_id": jid,
        "description": description,
        "tags": [],
    }


def score_job_against_resume(
    job: dict[str, Any],
    parsed_resume: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    """Compute a transparent 0-100 match score, matched skills, missing skills, and rationale."""
    resume_skills = [s.strip() for s in parsed_resume.get("skills", []) if s.strip()]
    resume_skills_low = {s.lower(): s for s in resume_skills}
    resume_text_low = (parsed_resume.get("plain_text") or "").lower()

    title_low = (job.get("title") or "").lower()
    desc_low = (job.get("description") or "").lower()
    tags_low = " ".join(str(t).lower() for t in (job.get("tags") or []))
    job_blob = f"{title_low} {tags_low} {desc_low}"

    # Check excluded keywords first
    excluded = [k.strip().lower() for k in (profile.get("excluded_keywords") or "").split(",") if k.strip()]
    for ex in excluded:
        if re.search(rf"\b{re.escape(ex)}\b", title_low):
            return {
                "match_score": 5.0,
                "matched_skills": [],
                "missing_skills": [],
                "match_reason": f"Penalized due to excluded keyword '{ex}' in title.",
            }

    # Find skills mentioned in the job
    job_required_skills: list[str] = []
    seen_req: set[str] = set()
    for ks in KNOWN_SKILLS:
        if re.search(rf"(?<![a-z0-9]){re.escape(ks)}(?![a-z0-9])", job_blob):
            if ks not in seen_req:
                seen_req.add(ks)
                job_required_skills.append(ks.title() if len(ks) > 3 else ks.upper())

    for sk_low, sk_orig in resume_skills_low.items():
        if sk_low not in seen_req and len(sk_low) >= 2:
            if re.search(rf"(?<![a-z0-9]){re.escape(sk_low)}(?![a-z0-9])", job_blob):
                seen_req.add(sk_low)
                job_required_skills.append(sk_orig)

    matched_skills: list[str] = []
    missing_skills: list[str] = []
    for req in job_required_skills:
        rl = req.lower()
        if rl in resume_skills_low or re.search(rf"(?<![a-z0-9]){re.escape(rl)}(?![a-z0-9])", resume_text_low):
            matched_skills.append(req)
        else:
            missing_skills.append(req)

    # Skill overlap score (up to 55 pts)
    if job_required_skills:
        skill_ratio = len(matched_skills) / max(len(job_required_skills), 1)
        skill_score = min(55.0, skill_ratio * 55.0 + min(len(matched_skills) * 2.5, 12.0))
    else:
        skill_score = 22.0

    # Target role title alignment (up to 28 pts)
    target_roles = [r.strip().lower() for r in (profile.get("target_roles") or "").split(",") if r.strip()]
    role_score = 10.0
    best_role = ""
    for role in target_roles:
        role_words = [w for w in role.split() if len(w) > 2]
        hits = sum(1 for w in role_words if w in title_low)
        if role in title_low:
            role_score = 28.0
            best_role = role
            break
        elif hits > 0:
            candidate_score = min(24.0, 10.0 + hits * 7.0)
            if candidate_score > role_score:
                role_score = candidate_score
                best_role = role

    # Location / remote alignment (up to 17 pts)
    loc_blob = f"{job.get('location', '')} {job.get('remote_type', '')}".lower()
    pref_locs = [l.strip().lower() for l in (profile.get("preferred_locations") or "").split(",") if l.strip()]
    remote_only = bool(profile.get("remote_only"))
    loc_score = 9.0
    if "remote" in loc_blob:
        loc_score = 17.0
    elif remote_only:
        loc_score = 2.0
    elif any(pl in loc_blob for pl in pref_locs):
        loc_score = 15.0

    total = round(min(99.0, max(5.0, skill_score + role_score + loc_score)), 1)
    reasons = []
    if matched_skills:
        reasons.append(f"{len(matched_skills)} matched skills ({', '.join(matched_skills[:5])})")
    if best_role:
        reasons.append(f"title matches '{best_role}'")
    if "remote" in loc_blob:
        reasons.append("remote-friendly")
    if missing_skills:
        reasons.append(f"gaps: {', '.join(missing_skills[:3])}")

    return {
        "match_score": total,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "match_reason": "; ".join(reasons) or "General keyword alignment",
    }


async def _timed_fetch(source_key: str, fn: Any, *args: Any) -> tuple[str, list[dict[str, Any]], int, str]:
    t0 = time.perf_counter()
    try:
        rows = await asyncio.to_thread(fn, *args)
        ms = int((time.perf_counter() - t0) * 1000)
        return source_key, rows, ms, ""
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return source_key, [], ms, str(exc)[:240]


async def discover_jobs(
    query: str,
    connections: dict[str, Any],
    parsed_resume: dict[str, Any],
    profile: dict[str, Any],
    max_per_source: int = 12,
    user_id: int = 1,
) -> dict[str, Any]:
    """Run live multi-source job discovery concurrently and record monitoring telemetry."""
    from app.db import get_conn
    from app.services.source_monitor import record_source_check

    db_sources: list[dict[str, Any]] = []
    try:
        with get_conn() as conn:
            db_sources = [dict(r) for r in conn.execute("SELECT * FROM job_sources WHERE user_id = ? AND enabled = 1", (user_id,)).fetchall()]
    except Exception:
        db_sources = []

    enabled = {s["source_key"] for s in db_sources} if db_sources else set(connections.get("enabled_sources") or [])
    tasks: list[tuple[str, Any]] = []

    if "remotive" in enabled:
        tasks.append(("remotive", _timed_fetch("remotive", _fetch_remotive, query, max_per_source)))
    if "himalayas" in enabled:
        tasks.append(("himalayas", _timed_fetch("himalayas", _fetch_himalayas, query, max_per_source)))
    if "remoteok" in enabled:
        tasks.append(("remoteok", _timed_fetch("remoteok", _fetch_remoteok, query, max_per_source)))
    if "arbeitnow" in enabled:
        tasks.append(("arbeitnow", _timed_fetch("arbeitnow", _fetch_arbeitnow, query, max_per_source)))
    if "jobicy" in enabled:
        tasks.append(("jobicy", _timed_fetch("jobicy", _fetch_jobicy, query, max_per_source)))
    if "themuse" in enabled:
        tasks.append(("themuse", _timed_fetch("themuse", _fetch_themuse, query, max_per_source)))
    if "hn_jobs" in enabled:
        tasks.append(("hn_jobs", _timed_fetch("hn_jobs", _fetch_hn_jobs, query, max_per_source)))
    if "weworkremotely" in enabled:
        tasks.append(
            (
                "weworkremotely",
                _timed_fetch("weworkremotely", _fetch_rss_feed, "https://weworkremotely.com/remote-jobs.rss", "weworkremotely", query, max_per_source),
            )
        )
    if "hiring_cafe" in enabled:
        tasks.append(("hiring_cafe", _timed_fetch("hiring_cafe", _fetch_hiring_cafe_mcp, query, max_per_source)))

    # Custom RSS sources registered in job_sources table
    for src in db_sources:
        if src.get("adapter") == "rss":
            cfg = json.loads(src.get("config_json") or "{}")
            feed_url = cfg.get("feed_url") or src["website_url"]
            if feed_url.startswith(("http://", "https://")):
                tasks.append((src["source_key"], _timed_fetch(src["source_key"], _fetch_rss_feed, feed_url, src["source_key"], query, max_per_source)))

    for idx, feed_url in enumerate((connections.get("custom_feeds") or [])[:5]):
        if feed_url.strip().startswith(("http://", "https://")):
            tasks.append(
                (f"rss:{idx+1}", _timed_fetch(f"rss_{idx+1}", _fetch_rss_feed, feed_url.strip(), f"rss_{idx+1}", query, max_per_source))
            )

    if "greenhouse" in enabled:
        for slug in (connections.get("greenhouse_boards") or [])[:6]:
            if slug.strip():
                tasks.append(("greenhouse", _timed_fetch(f"greenhouse:{slug}", _fetch_greenhouse_board, slug.strip(), query, 8)))
    if "lever" in enabled:
        for slug in (connections.get("lever_boards") or [])[:6]:
            if slug.strip():
                tasks.append(("lever", _timed_fetch(f"lever:{slug}", _fetch_lever_board, slug.strip(), query, 8)))
    if "ashby" in enabled:
        for slug in (connections.get("ashby_boards") or [])[:6]:
            if slug.strip():
                tasks.append(("ashby", _timed_fetch(f"ashby:{slug}", _fetch_ashby_board, slug.strip(), query, 8)))
    if "smartrecruiters" in enabled:
        for slug in (connections.get("smartrecruiters_boards") or [])[:6]:
            if slug.strip():
                tasks.append(("smartrecruiters", _timed_fetch(f"smartrecruiters:{slug}", _fetch_smartrecruiters_board, slug.strip(), query, 8)))
    if "workable" in enabled:
        for slug in (connections.get("workable_boards") or [])[:6]:
            if slug.strip():
                tasks.append(("workable", _timed_fetch(f"workable:{slug}", _fetch_workable_board, slug.strip(), query, 8)))

    results = await asyncio.gather(*(t[1] for t in tasks), return_exceptions=True)

    jobs: list[dict[str, Any]] = []
    source_stats: dict[str, Any] = {}
    agg_by_parent: dict[str, dict[str, Any]] = {}
    seen_keys: set[str] = set()

    for (parent_key, _), res in zip(tasks, results):
        if isinstance(res, Exception):
            label, rows, ms, err = parent_key, [], 0, str(res)[:240]
        else:
            label, rows, ms, err = res

        source_stats[label] = {"count": len(rows), "error": err, "latency_ms": ms}
        bucket = agg_by_parent.setdefault(parent_key, {"count": 0, "ms": [], "errors": []})
        bucket["count"] += len(rows)
        bucket["ms"].append(ms)
        if err:
            bucket["errors"].append(err)

        for job in rows:
            dedup = f"{job['company'].lower()}::{job['title'].lower()}"
            if dedup in seen_keys:
                continue
            seen_keys.add(dedup)
            scored = score_job_against_resume(job, parsed_resume, profile)
            job.update(scored)
            jobs.append(job)

    for parent_key, info in agg_by_parent.items():
        avg_ms = int(sum(info["ms"]) / max(len(info["ms"]), 1))
        if info["errors"] and info["count"] == 0:
            err_msg = "; ".join(info["errors"])[:260]
            st = "degraded" if ("403" in err_msg or "401" in err_msg or "SSL" in err_msg) else "down"
            record_source_check(parent_key, st, avg_ms, 0, err_msg, user_id=user_id)
        else:
            record_source_check(parent_key, "healthy", avg_ms, info["count"], "", user_id=user_id)

    jobs.sort(key=lambda j: j["match_score"], reverse=True)
    return {"jobs": jobs, "source_stats": source_stats}
