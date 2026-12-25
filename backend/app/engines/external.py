"""Adapters for the two outside scanners. Each one runs the scanner's CLI as a separate
process and translates its report into our Finding shape.

Running them as processes (not importing them) keeps them at arm's length: a crash or a hang
in a scanner cannot take the API down, and we can enforce a timeout.
"""
import json
import os
import subprocess
import time
from pathlib import Path

from .. import config
from ..models import EngineRun, Finding

# Each scanner has its own labels. This is where they become our categories.
_SKILLSPECTOR_CATEGORIES = {
    "prompt injection": "prompt_injection",
    "data exfiltration": "data_exfiltration",
    "privilege escalation": "secrets",
    "supply chain": "supply_chain",
    "tool misuse": "destructive",
    "agent snooping": "excess_permissions",
    "excessive agency": "excess_permissions",
    "secrets": "secrets",
    "obfuscation": "hidden_content",
}
_MCP_THREATS = {
    "PROMPT INJECTION": "prompt_injection",
    "DATA EXFILTRATION": "data_exfiltration",
    "CREDENTIAL HARVESTING": "secrets",
    "CODE EXECUTION": "remote_code",
    "COMMAND INJECTION": "remote_code",
    "TOOL POISONING": "prompt_injection",
    "SYSTEM MANIPULATION": "destructive",
}


def _run(command: list[str]) -> tuple[int, str, str]:
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", NO_COLOR="1")
    done = subprocess.run(command, capture_output=True, timeout=config.ENGINE_TIMEOUT_SECONDS, env=env)
    return done.returncode, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")


def _json_from(stdout: str) -> dict:
    start = stdout.find("{")
    if start < 0:
        raise ValueError("scanner printed no JSON")
    return json.loads(stdout[start:])


def _guarded(name: str, binary: str | None, work) -> tuple[list[Finding], EngineRun]:
    """Shared error handling: an engine that fails is reported as failed, never silently dropped."""
    if not binary:
        return [], EngineRun(name, "skipped", detail="not installed on this server")
    started = time.monotonic()
    try:
        findings, version = work()
        return findings, EngineRun(name, "ok", version, round(time.monotonic() - started, 2), len(findings))
    except subprocess.TimeoutExpired:
        return [], EngineRun(name, "failed", seconds=config.ENGINE_TIMEOUT_SECONDS, detail="timed out. Large repositories are slow: scan one skill folder instead of the whole repo.")
    except Exception as error:  # noqa: BLE001 - any scanner failure must not break the scan
        return [], EngineRun(name, "failed", seconds=round(time.monotonic() - started, 2), detail=str(error)[:300])


def run_skillspector(root: Path) -> tuple[list[Finding], EngineRun]:
    def work():
        # --no-llm: static analysis only. No model key needed and no file content leaves the server.
        code, stdout, stderr = _run([config.SKILLSPECTOR_BIN, "scan", str(root), "--no-llm", "--format", "json"])
        if code not in (0, 1):  # 1 just means "issues found"
            raise RuntimeError(stderr.strip()[-300:] or f"exit code {code}")
        report = _json_from(stdout)
        findings = []
        for issue in report.get("issues", []):
            location = issue.get("location") or {}
            category = str(issue.get("category", ""))
            pattern = str(issue.get("pattern", ""))
            mapped = _SKILLSPECTOR_CATEGORIES.get(category.lower())
            if not mapped:  # YARA matches carry the real topic inside the rule name
                lowered = pattern.lower()
                mapped = next((value for key, value in (
                    ("injection", "prompt_injection"), ("poison", "prompt_injection"), ("exfil", "data_exfiltration"),
                    ("credential", "secrets"), ("secret", "secrets"), ("obfusc", "hidden_content"),
                ) if key in lowered), "other")
            title = pattern.split(":", 1)[1].split("[")[0].strip() if pattern.startswith("YARA rule") else f"{category}: {pattern}"
            findings.append(Finding(
                engine="skillspector", rule_id=str(issue.get("id", "")), title=title[:140],
                severity=issue.get("severity"), category=mapped,
                file=str(location.get("file", "")), line=int(location.get("start_line") or 0),
                snippet=str(issue.get("finding", "")), explanation=str(issue.get("explanation", "")),
                remediation=str(issue.get("remediation", "")),
            ))
        return findings, str(report.get("metadata", {}).get("skillspector_version", ""))

    return _guarded("skillspector", config.SKILLSPECTOR_BIN, work)


def run_mcp_scanner(tools_file: Path) -> tuple[list[Finding], EngineRun]:
    def work():
        # "static" mode reads tool definitions from a file. It never connects to or starts a server.
        code, stdout, stderr = _run([
            config.MCP_SCANNER_BIN, "--analyzers", "yara", "--format", "raw", "static", "--tools", str(tools_file),
        ])
        if code != 0:
            raise RuntimeError(stderr.strip()[-300:] or f"exit code {code}")
        report = _json_from(stdout)
        findings = []
        for result in report.get("scan_results", []):
            name = str(result.get("tool_name", "?"))
            for analyzer, detail in (result.get("findings") or {}).items():
                taxonomy = {str(t.get("scanner_category", "")).upper(): t for t in detail.get("mcp_taxonomies") or []}
                for threat in detail.get("threat_names") or []:
                    info = taxonomy.get(threat.upper(), {})
                    findings.append(Finding(
                        engine="mcp-scanner", rule_id=str(info.get("aisubtech") or analyzer),
                        title=threat.title(), severity=detail.get("severity"),
                        category=_MCP_THREATS.get(threat.upper(), "other"),
                        file=f"tool:{name}", snippet=str(result.get("tool_description", "")),
                        explanation=str(info.get("description") or detail.get("threat_summary", "")),
                        remediation="Rewrite the tool description so it only states what the tool does.",
                    ))
        return findings, ""

    return _guarded("mcp-scanner", config.MCP_SCANNER_BIN, work)
