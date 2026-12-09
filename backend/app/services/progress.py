"""Live progress for slow requests (question generation, CV analysis, scoring).

The browser sends a random ``X-Progress-Id`` header with a slow request and polls ``GET /api/progress/{id}``
meanwhile. Services call ``step("...")`` as they go; ``complete_json`` notes which model is working. Progress is kept
in memory for a few minutes only and is visible only to the account that started it.
"""
import re
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

KEEP_SECONDS = 600
VALID_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")

_lock = threading.Lock()
_runs: dict[str, dict] = {}
_current: ContextVar[str | None] = ContextVar("progress_id", default=None)


def _prune(now: float) -> None:
    for key in [k for k, run in _runs.items() if now - run["updated"] > KEEP_SECONDS]:
        del _runs[key]


@contextmanager
def track(progress_id: str | None, user_id: str):
    """Record the steps of the enclosed work under progress_id (ignored when missing or malformed)."""
    if not progress_id or not VALID_ID.match(progress_id):
        yield
        return
    now = time.time()
    with _lock:
        _prune(now)
        _runs[progress_id] = {"user_id": user_id, "started": now, "updated": now, "done": False, "failed": False, "steps": []}
    token = _current.set(progress_id)
    try:
        yield
    except BaseException:
        _finish(progress_id, failed=True)
        raise
    else:
        _finish(progress_id)
    finally:
        _current.reset(token)


def _finish(progress_id: str, failed: bool = False) -> None:
    now = time.time()
    with _lock:
        run = _runs.get(progress_id)
        if not run:
            return
        for item in run["steps"]:
            if item["status"] == "running":
                item.update(status="failed" if failed else "done", ended=now)
        run.update(done=True, failed=failed, updated=now)


def step(label: str) -> None:
    """Start a new step (the previous one is marked done). No-op outside track()."""
    progress_id = _current.get()
    if not progress_id:
        return
    now = time.time()
    with _lock:
        run = _runs.get(progress_id)
        if not run:
            return
        for item in run["steps"]:
            if item["status"] == "running":
                item.update(status="done", ended=now)
        run["steps"].append({"label": label, "status": "running", "started": now, "ended": None, "model": ""})
        run["updated"] = now


def note_model(name: str | None) -> None:
    """Attach the model doing the current step's work (shown next to the step)."""
    progress_id = _current.get()
    if not progress_id or not name:
        return
    with _lock:
        run = _runs.get(progress_id)
        if run and run["steps"] and run["steps"][-1]["status"] == "running":
            run["steps"][-1]["model"] = name


def read(progress_id: str, user_id: str) -> dict | None:
    now = time.time()
    with _lock:
        run = _runs.get(progress_id)
        if not run or run["user_id"] != user_id:
            return None
        return {
            "done": run["done"], "failed": run["failed"], "elapsed": round(now - run["started"], 1),
            "steps": [{"label": s["label"], "status": s["status"], "model": s["model"],
                       "seconds": round((s["ended"] or now) - s["started"], 1)} for s in run["steps"]],
        }
