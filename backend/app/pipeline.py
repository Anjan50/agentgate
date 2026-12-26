"""The scan pipeline and the background worker that runs it.

    fetch  ->  run engines  ->  merge  ->  ignore rules  ->  score  ->  compare  ->  policy  ->  save

One worker thread runs scans one at a time. That is on purpose: the server is small, and a
queue you can reason about beats parallel scans fighting for memory.
"""
import hashlib
import json
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import config, fetch, gate, store
from .engines import external, native
from .models import SEVERITIES, EngineRun

_jobs: "queue.Queue[tuple[str, dict]]" = queue.Queue()
_last_activity = time.time()
_started = False
# What each running scan is doing right now. Kept in memory only: it is gone the moment the scan ends.
_stages: dict[str, str] = {}


def stage_of(scan_id: str) -> str:
    return _stages.get(scan_id, "")


def touch() -> None:
    """Record that someone is using the server. The idle shutdown timer reads this."""
    global _last_activity
    _last_activity = time.time()


def idle_seconds() -> float:
    return time.time() - _last_activity


def submit(kind: str, target_key: str, label: str, job: dict) -> str:
    if store.pending_count() >= config.MAX_QUEUE:
        raise fetch.FetchError("The scan queue is full. Try again in a minute.")
    scan_id = store.create(kind, target_key, label)
    _jobs.put((scan_id, dict(job, kind=kind, target_key=target_key)))
    touch()
    return scan_id


def parse_tools(text: str) -> list[dict]:
    """Accept either {"tools": [...]} (the MCP tools/list answer) or a bare list."""
    try:
        data = json.loads(text)
    except ValueError as error:
        raise fetch.FetchError(f"Tools JSON could not be read: {error}") from error
    tools = data.get("tools") if isinstance(data, dict) else data
    if isinstance(data, dict) and isinstance(data.get("result"), dict):
        tools = data["result"].get("tools")
    if not isinstance(tools, list) or not tools or not all(isinstance(t, dict) and t.get("name") for t in tools):
        raise fetch.FetchError('Expected {"tools": [{"name": ..., "description": ...}]} with at least one tool.')
    if len(tools) > 500:
        raise fetch.FetchError("Too many tools (limit 500).")
    return tools


def _native(work) -> tuple[list, EngineRun]:
    started = time.monotonic()
    try:
        findings = work()
        return findings, EngineRun(native.ENGINE, "ok", native.VERSION, round(time.monotonic() - started, 2), len(findings))
    except Exception as error:  # noqa: BLE001
        return [], EngineRun(native.ENGINE, "failed", detail=str(error)[:300])


def run_scan(scan_id: str, job: dict) -> None:
    workdir = Path(tempfile.mkdtemp(prefix="gate-"))
    try:
        store.update(scan_id, status="running")
        _stages[scan_id] = "fetch"
        results = []
        if job["kind"] == "mcp_tools":
            tools = parse_tools(job["tools_json"])
            tools_file = workdir / "tools.json"
            tools_file.write_text(json.dumps({"tools": tools}), encoding="utf-8")
            _stages[scan_id] = "rules"
            results.append(_native(lambda: native.scan_mcp_tools(tools)))
            _stages[scan_id] = "mcp-scanner"
            results.append(external.run_mcp_scanner(tools_file))
            scanned = {"tools": len(tools)}
        else:
            if job.get("zip_path"):
                root = fetch.unpack_zip(Path(job["zip_path"]).read_bytes(), workdir / "src")
            else:
                root = fetch.download_github(fetch.parse_github_url(job["url"]), workdir / "src")
            _stages[scan_id] = "rules"
            results.append(_native(lambda: native.scan_directory(root)))
            _stages[scan_id] = "skillspector"
            results.append(external.run_skillspector(root))
            scanned = {"files": sum(1 for p in root.rglob("*") if p.is_file())}

        _stages[scan_id] = "decide"
        engines = [run for _, run in results]
        findings = gate.merge([f for found, _ in results for f in found])
        policy = gate.parse_policy(gate.load_policy_text())
        notes = gate.apply_ignores(findings, policy)
        score = gate.risk_score(findings)
        changes = gate.compare(findings, store.previous_done(job["target_key"], scan_id))
        decision = gate.decide(findings, engines, policy, score, changes["has_previous"])
        open_findings = [f for f in findings if not f.suppressed]
        report = {
            "findings": [f.to_dict() for f in findings],
            "engines": [e.to_dict() for e in engines],
            "counts": {s: sum(1 for f in open_findings if f.severity == s) for s in SEVERITIES},
            "suppressed_count": len(findings) - len(open_findings),
            "changes": changes, "decision": decision, "policy_notes": notes, "scanned": scanned,
        }
        store.update(scan_id, status="done", finished=time.time(), verdict=decision["verdict"], score=score, report=report)
    except (fetch.FetchError, gate.PolicyError) as error:
        store.update(scan_id, status="error", finished=time.time(), error=str(error))
    except Exception as error:  # noqa: BLE001 - never let one scan kill the worker
        store.update(scan_id, status="error", finished=time.time(), error=f"Unexpected error: {error.__class__.__name__}")
    finally:
        _stages.pop(scan_id, None)
        shutil.rmtree(workdir, ignore_errors=True)  # scanned code never stays on disk
        if job.get("zip_path"):
            Path(job["zip_path"]).unlink(missing_ok=True)
        touch()


def _worker() -> None:
    while True:
        scan_id, job = _jobs.get()
        run_scan(scan_id, job)


def _idle_watchdog() -> None:
    """Power the machine off when nobody has used it for a while, so it stops costing money."""
    limit = config.IDLE_SHUTDOWN_MINUTES * 60
    while True:
        time.sleep(30)
        if store.pending_count() == 0 and idle_seconds() > limit:
            subprocess.run(config.SHUTDOWN_COMMAND, shell=True, check=False)  # noqa: S602 - operator-set command
            time.sleep(600)


def start_background() -> None:
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_worker, daemon=True, name="scan-worker").start()
    if config.IDLE_SHUTDOWN_MINUTES > 0:
        threading.Thread(target=_idle_watchdog, daemon=True, name="idle-watchdog").start()


def tools_key(text: str) -> str:
    """Tool sets have no URL, so the user's label is the identity; fall back to a content hash."""
    return "mcp:" + hashlib.sha256(text.encode()).hexdigest()[:16]
