"""Optional Playwright Chromium automation with persistent authenticated browser profile."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from typing import Any

from app.db import user_browser_profile_dir


def _is_headless_env() -> bool:
    return sys.platform != "win32" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY")


def _chromium_launch_args() -> list[str]:
    if sys.platform != "win32":
        return ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
    return []


def playwright_status(user_id: int = 1) -> dict[str, Any]:
    prof_dir = user_browser_profile_dir(user_id)
    spec = importlib.util.find_spec("playwright")
    has_profile = prof_dir.exists() and any(prof_dir.iterdir())
    if not spec:
        return {
            "installed": False,
            "profile_exists": has_profile,
            "message": "Playwright not installed. Optional: run `pip install playwright && playwright install chromium` for live screenshots, authenticated sessions, and auto-submit.",
        }
    return {
        "installed": True,
        "profile_exists": has_profile,
        "message": "Playwright + Persistent Browser Profile ready." if has_profile else "Playwright ready (no saved login session yet).",
    }


def _detect_human_gate(page_text: str, page_url: str) -> str | None:
    low = (page_text or "").lower()
    url_low = (page_url or "").lower()
    if any(k in low for k in ("verify you are human", "i am not a robot", "recaptcha", "hcaptcha", "turnstile", "captcha")):
        return "CAPTCHA / anti-bot check detected. Please complete verification directly in a visible browser window."
    if any(k in url_low for k in ("/login", "/signin", "accounts.google.com", "linkedin.com/uas/login")):
        return "Authentication / login required on target site. Use 'Launch Login Browser' in Credentials to sign in once."
    return None


async def _open_context(playwright: Any, headless: bool, use_persistent: bool, user_id: int = 1):
    effective_headless = True if _is_headless_env() else headless
    launch_args = _chromium_launch_args()
    if use_persistent:
        prof_dir = user_browser_profile_dir(user_id)
        context = await playwright.chromium.launch_persistent_context(
            str(prof_dir),
            headless=effective_headless,
            args=launch_args,
            viewport={"width": 1280, "height": 900},
        )
        return None, context
    browser = await playwright.chromium.launch(headless=effective_headless, args=launch_args)
    context = await browser.new_context(viewport={"width": 1280, "height": 900})
    return browser, context


async def _fill_page_fields(page: Any, filled_fields: list[dict[str, Any]], resume_file_path: str) -> tuple[int, list[str]]:
    filled_count = 0
    logs: list[str] = []
    for field in filled_fields:
        name = field.get("name") or ""
        label = field.get("label") or ""
        val = field.get("value") or ""
        ftype = field.get("type") or "text"
        if not val and ftype != "file":
            continue
        try:
            if ftype == "file" and resume_file_path and Path(resume_file_path).exists():
                file_inputs = page.locator('input[type="file"]')
                if await file_inputs.count() > 0:
                    await file_inputs.first.set_input_files(resume_file_path)
                    filled_count += 1
                    logs.append(f"Attached resume ({Path(resume_file_path).name}).")
                continue

            locator = None
            if name:
                cand = page.locator(f'[name="{name}"], #{name}').first
                if await cand.count() > 0:
                    locator = cand
            if locator is None and label:
                cand = page.get_by_label(label, exact=False).first
                if await cand.count() > 0:
                    locator = cand

            if locator is not None:
                tag_name = await locator.evaluate("el => el.tagName.toLowerCase()")
                if tag_name == "select":
                    await locator.select_option(label=val)
                else:
                    await locator.fill(val)
                filled_count += 1
        except Exception:
            continue
    return filled_count, logs


async def prepare_in_browser(
    apply_url: str,
    filled_fields: list[dict[str, Any]],
    resume_file_path: str,
    screenshot_path: Path,
    headless: bool = True,
    use_persistent: bool = True,
    user_id: int = 1,
) -> dict[str, Any]:
    if not playwright_status(user_id)["installed"]:
        return {"ok": False, "skipped": True, "screenshot_path": "", "log": "Playwright not installed; staged structured form packet."}

    try:
        from playwright.async_api import async_playwright
    except Exception as exc:
        return {"ok": False, "skipped": True, "screenshot_path": "", "log": str(exc)}

    screenshot_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        async with async_playwright() as p:
            browser, context = await _open_context(p, headless=headless, use_persistent=use_persistent, user_id=user_id)
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(apply_url, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(1200)

            body_text = await page.inner_text("body")
            gate = _detect_human_gate(body_text, page.url)
            if gate:
                await page.screenshot(path=str(screenshot_path), full_page=False)
                await context.close()
                if browser:
                    await browser.close()
                return {
                    "ok": False,
                    "needs_user_action": True,
                    "screenshot_path": str(screenshot_path),
                    "log": gate,
                }

            filled_count, logs = await _fill_page_fields(page, filled_fields, resume_file_path)
            await page.screenshot(path=str(screenshot_path), full_page=True)
            await context.close()
            if browser:
                await browser.close()
            logs.append(f"Pre-filled {filled_count} DOM field(s) in Chromium and captured pre-submission screenshot.")
            return {
                "ok": True,
                "needs_user_action": False,
                "screenshot_path": str(screenshot_path),
                "log": "\n".join(logs),
            }
    except Exception as exc:
        return {"ok": False, "needs_user_action": False, "screenshot_path": "", "log": f"Browser pre-fill warning: {exc}"}


async def submit_in_browser(
    apply_url: str,
    filled_fields: list[dict[str, Any]],
    resume_file_path: str,
    screenshot_path: Path,
    headless: bool = False,
    use_persistent: bool = True,
    user_id: int = 1,
) -> dict[str, Any]:
    if not playwright_status(user_id)["installed"]:
        return {
            "ok": False,
            "manual_handoff": True,
            "screenshot_path": "",
            "log": "Playwright is not installed. Approved application packet is ready — use the Universal AutoFill Bookmarklet or open the job link.",
        }

    try:
        from playwright.async_api import async_playwright
    except Exception as exc:
        return {"ok": False, "manual_handoff": True, "screenshot_path": "", "log": str(exc)}

    try:
        async with async_playwright() as p:
            browser, context = await _open_context(p, headless=headless, use_persistent=use_persistent, user_id=user_id)
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(apply_url, wait_until="domcontentloaded", timeout=25000)
            await page.wait_for_timeout(1200)

            body_text = await page.inner_text("body")
            gate = _detect_human_gate(body_text, page.url)
            if gate:
                await page.screenshot(path=str(screenshot_path), full_page=False)
                await context.close()
                if browser:
                    await browser.close()
                return {"ok": False, "needs_user_action": True, "screenshot_path": str(screenshot_path), "log": gate}

            await _fill_page_fields(page, filled_fields, resume_file_path)
            submit_btn = page.locator('button[type="submit"], input[type="submit"]').first
            if await submit_btn.count() == 0:
                await page.screenshot(path=str(screenshot_path), full_page=True)
                await context.close()
                if browser:
                    await browser.close()
                return {
                    "ok": False,
                    "needs_user_action": True,
                    "screenshot_path": str(screenshot_path),
                    "log": "Could not locate a submit button automatically. Please review and submit manually.",
                }

            await submit_btn.click()
            await page.wait_for_timeout(2500)
            post_text = await page.inner_text("body")
            gate_after = _detect_human_gate(post_text, page.url)
            await page.screenshot(path=str(screenshot_path), full_page=True)
            await context.close()
            if browser:
                await browser.close()

            if gate_after:
                return {"ok": False, "needs_user_action": True, "screenshot_path": str(screenshot_path), "log": gate_after}

            return {
                "ok": True,
                "needs_user_action": False,
                "screenshot_path": str(screenshot_path),
                "log": f"Submitted form at {page.url} and captured confirmation screenshot.",
            }
    except Exception as exc:
        return {"ok": False, "needs_user_action": True, "screenshot_path": "", "log": f"Browser submission error: {exc}"}


async def launch_login_browser(login_url: str = "https://www.linkedin.com/login", user_id: int = 1) -> dict[str, Any]:
    """Open a visible persistent Chromium session so the user can authenticate once on job portals."""
    if _is_headless_env():
        return {
            "ok": False,
            "message": "Interactive login browser requires a desktop display and cannot open inside a headless cloud container.",
        }
    if not playwright_status(user_id)["installed"]:
        return {"ok": False, "message": "Playwright is not installed yet. Install with: pip install playwright && playwright install chromium"}
    try:
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            prof_dir = user_browser_profile_dir(user_id)
            context = await p.chromium.launch_persistent_context(
                str(prof_dir),
                headless=False,
                viewport={"width": 1280, "height": 860},
            )
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(login_url, wait_until="domcontentloaded", timeout=25000)
            # Wait up to 3 minutes for user to finish signing in & close the window
            await page.wait_for_event("close", timeout=180000)
            await context.close()
        return {"ok": True, "message": "Authenticated browser session saved to persistent profile."}
    except Exception as exc:
        return {"ok": False, "message": f"Browser login session ended: {exc}"}
