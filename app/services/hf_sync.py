"""Optional zero-cost persistence for Hugging Face Spaces via a private HF Dataset repo."""

from __future__ import annotations

import asyncio
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

import app.db as db_mod

_sync_task: asyncio.Task | None = None
_last_fingerprint: str = ""


def _hf_config() -> tuple[str, str]:
    token = (os.getenv("HF_TOKEN") or "").strip()
    repo = (os.getenv("HF_DATASET_REPO") or "").strip()
    return token, repo


def persistence_status() -> dict[str, Any]:
    token, repo = _hf_config()
    if token and repo:
        return {
            "enabled": True,
            "backend": "hf_dataset",
            "repo": repo,
            "message": f"Syncing SQLite & artifacts to private HF Dataset '{repo}'.",
        }
    return {
        "enabled": False,
        "backend": "local_disk",
        "repo": "",
        "message": "Using local DATA_DIR storage (set HF_TOKEN + HF_DATASET_REPO for free cloud persistence).",
    }


def _compute_data_fingerprint() -> str:
    parts: list[str] = []
    for p in (db_mod.DB_PATH, Path(f"{db_mod.DB_PATH}-wal")):
        if p.exists():
            st = p.stat()
            parts.append(f"{p.name}:{st.st_mtime_ns}:{st.st_size}")
    for sub in (db_mod.GENERATED_DIR, db_mod.SCREENSHOT_DIR):
        if sub.exists():
            files = [f for f in sub.rglob("*") if f.is_file()]
            total_size = sum(f.stat().st_size for f in files)
            latest_mtime = max((f.stat().st_mtime_ns for f in files), default=0)
            parts.append(f"{sub.name}:{len(files)}:{total_size}:{latest_mtime}")
    return "|".join(parts)


def restore_data_from_hf() -> dict[str, Any]:
    """Restore SQLite DB and generated artifacts from HF Dataset if local DB does not exist yet."""
    global _last_fingerprint
    token, repo = _hf_config()
    if not (token and repo):
        return {"ok": False, "skipped": True, "reason": "HF_TOKEN / HF_DATASET_REPO not configured."}

    db_mod.ensure_dirs()
    if db_mod.DB_PATH.exists() and db_mod.DB_PATH.stat().st_size > 0:
        _last_fingerprint = _compute_data_fingerprint()
        return {"ok": True, "skipped": True, "reason": "Local database already present."}

    try:
        from huggingface_hub import HfApi, snapshot_download  # type: ignore
    except Exception as exc:
        return {"ok": False, "error": f"huggingface_hub unavailable: {exc}"}

    try:
        api = HfApi(token=token)
        api.create_repo(repo_id=repo, repo_type="dataset", private=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(
                snapshot_download(
                    repo_id=repo,
                    repo_type="dataset",
                    token=token,
                    local_dir=tmp,
                )
            )
            src_db = snap / "autojobapply.db"
            if src_db.exists() and src_db.stat().st_size > 0:
                shutil.copy2(src_db, db_mod.DB_PATH)
            for name, dest in (
                ("generated", db_mod.GENERATED_DIR),
                ("screenshots", db_mod.SCREENSHOT_DIR),
            ):
                src_dir = snap / name
                if src_dir.exists() and src_dir.is_dir():
                    shutil.copytree(src_dir, dest, dirs_exist_ok=True)
        _last_fingerprint = _compute_data_fingerprint()
        return {"ok": True, "restored": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def sync_data_to_hf(force: bool = False) -> dict[str, Any]:
    """Create a consistent SQLite snapshot + artifacts and upload to HF Dataset if changed."""
    global _last_fingerprint
    token, repo = _hf_config()
    if not (token and repo):
        return {"ok": False, "skipped": True}
    if not db_mod.DB_PATH.exists():
        return {"ok": False, "skipped": True, "reason": "No database file yet."}

    fp = _compute_data_fingerprint()
    if not force and fp == _last_fingerprint:
        return {"ok": True, "skipped": True, "reason": "No changes since last sync."}

    try:
        from huggingface_hub import HfApi  # type: ignore
    except Exception as exc:
        return {"ok": False, "error": f"huggingface_hub unavailable: {exc}"}

    try:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            dst_db_path = stage / "autojobapply.db"
            src_conn = sqlite3.connect(str(db_mod.DB_PATH), timeout=15)
            dst_conn = sqlite3.connect(str(dst_db_path))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()

            for name, src_dir in (
                ("generated", db_mod.GENERATED_DIR),
                ("screenshots", db_mod.SCREENSHOT_DIR),
            ):
                if src_dir.exists() and any(src_dir.rglob("*")):
                    shutil.copytree(src_dir, stage / name, dirs_exist_ok=True)

            api = HfApi(token=token)
            api.create_repo(repo_id=repo, repo_type="dataset", private=True, exist_ok=True)
            api.upload_folder(
                folder_path=str(stage),
                repo_id=repo,
                repo_type="dataset",
                commit_message="Sync AutoJobApply state",
            )
        _last_fingerprint = fp
        return {"ok": True, "synced": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def _hf_sync_worker() -> None:
    interval = max(30, int(os.getenv("HF_SYNC_INTERVAL_SECONDS", "90")))
    while True:
        await asyncio.sleep(interval)
        await asyncio.to_thread(sync_data_to_hf, False)


def start_hf_sync_loop() -> None:
    global _sync_task
    token, repo = _hf_config()
    if not (token and repo):
        return
    if _sync_task is None or _sync_task.done():
        _sync_task = asyncio.create_task(_hf_sync_worker())


async def stop_hf_sync_loop() -> None:
    global _sync_task
    if _sync_task is not None and not _sync_task.done():
        _sync_task.cancel()
        try:
            await _sync_task
        except asyncio.CancelledError:
            pass
    _sync_task = None
    token, repo = _hf_config()
    if token and repo:
        await asyncio.to_thread(sync_data_to_hf, True)
