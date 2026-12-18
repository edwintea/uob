import fcntl
import json
import os
import tempfile
from datetime import datetime
from typing import List, Optional

from app.config import settings


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _default_state() -> dict:
    return {"jobs": {}, "chunks": []}


def _ensure_file() -> None:
    os.makedirs(settings.data_dir, exist_ok=True)
    if not os.path.exists(settings.state_file) or os.path.getsize(settings.state_file) == 0:
        with open(settings.state_file, "w", encoding="utf-8") as f:
            json.dump(_default_state(), f, indent=2)


def load_state() -> dict:
    os.makedirs(settings.data_dir, exist_ok=True)
    _ensure_file()
    with open(settings.state_file, "r", encoding="utf-8") as f:
        # Shared lock saat membaca agar tidak membaca file yang sedang ditulis
        fcntl.flock(f.fileno(), fcntl.LOCK_SH)
        try:
            raw = f.read().strip()
            if not raw:
                return _default_state()
            return json.loads(raw)
        except json.JSONDecodeError:
            return _default_state()
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def save_state(state: dict) -> None:
    os.makedirs(settings.data_dir, exist_ok=True)
    lock_path = f"{settings.state_file}.lock"
    with open(lock_path, "w", encoding="utf-8") as lock_file:
        # Exclusive lock + atomic write via temp file & os.replace
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            fd, tmp_path = tempfile.mkstemp(
                dir=settings.data_dir,
                prefix=".state_",
                suffix=".tmp",
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as tmp_f:
                    json.dump(state, tmp_f, indent=2)
                    tmp_f.flush()
                    os.fsync(tmp_f.fileno())
                os.replace(tmp_path, settings.state_file)
            except Exception:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
                raise
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _created_at_sort_key(job: dict) -> float:
    val = job.get("created_at")
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return 0.0
        try:
            return float(s)
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
            try:
                return datetime.strptime(s.replace("Z", "+00:00"), fmt).timestamp()
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return 0.0
    return 0.0


def upsert_job(job_id: str, patch: dict) -> dict:
    state = load_state()
    existing = state["jobs"].get(job_id, {})
    existing.update(patch)
    if "created_at" not in existing:
        existing["created_at"] = now_iso()
    existing["updated_at"] = now_iso()
    state["jobs"][job_id] = existing
    save_state(state)
    return existing


def get_job(job_id: str) -> Optional[dict]:
    state = load_state()
    return state["jobs"].get(job_id)


def list_jobs() -> List[dict]:
    state = load_state()
    jobs = list(state["jobs"].values())
    jobs.sort(key=_created_at_sort_key, reverse=True)
    return jobs


def replace_job_chunks(job_id: str, new_chunks: List[dict]) -> None:
    state = load_state()
    remaining = [c for c in state["chunks"] if c.get("job_id") != job_id]
    remaining.extend(new_chunks)
    state["chunks"] = remaining
    save_state(state)


def list_chunks(job_id: Optional[str] = None, domain: Optional[str] = None) -> List[dict]:
    state = load_state()
    chunks = state["chunks"]
    if job_id:
        chunks = [c for c in chunks if c.get("job_id") == job_id]
    if domain and domain != "ALL":
        chunks = [c for c in chunks if c.get("domain") == domain]
    return chunks
