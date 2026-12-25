"""The decision layer: merge findings from all engines, score them, compare with the last scan,
and apply the policy to reach PASS, WARN or FAIL.

Scanners only produce findings. This file is what turns findings into a decision.
"""
import datetime as dt
import fnmatch

import yaml

from . import config
from .models import SEVERITIES, SEVERITY_RANK, EngineRun, Finding

DEFAULT_POLICY = """\
# AgentGate policy. The gate reads this file on every scan.
version: 1

# FAIL when the number of open findings at a severity reaches the number here.
fail_on:
  critical: 1
  high: 1
  medium: 6

# WARN (still passes) at these counts.
warn_on:
  medium: 1
  low: 3

# FAIL when the 0-100 risk score goes above this.
max_risk_score: 60

# Any open finding in these categories fails the gate, whatever its severity.
block_categories:
  - hidden_content

# true = only findings that are NEW since the previous scan of the same target count.
# Useful for adopting the gate on an old project without fixing everything first.
baseline_mode: false

# true = FAIL if any scan engine was skipped or crashed (no silent gaps).
require_all_engines: false

# Accepted risks. Each needs a reason, and can expire so it gets looked at again.
ignore: []
#  - rule: AG-PI-03
#    path: "docs/*"
#    reason: "Documentation quotes the flag as an example of what not to do"
#    expires: 2027-06-30
"""

_WEIGHTS = {"critical": 40, "high": 15, "medium": 5, "low": 1, "info": 0}


class PolicyError(ValueError):
    pass


def load_policy_text() -> str:
    if config.POLICY_PATH.exists():
        return config.POLICY_PATH.read_text(encoding="utf-8")
    return DEFAULT_POLICY


def parse_policy(text: str) -> dict:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as error:
        raise PolicyError(f"Policy is not valid YAML: {error}") from error
    if not isinstance(data, dict):
        raise PolicyError("Policy must be a YAML mapping.")
    policy = {
        "fail_on": {}, "warn_on": {}, "max_risk_score": 100, "block_categories": [],
        "baseline_mode": False, "require_all_engines": False, "ignore": [],
    }
    for key in ("fail_on", "warn_on"):
        section = data.get(key) or {}
        if not isinstance(section, dict):
            raise PolicyError(f"{key} must be a mapping of severity to count.")
        for severity, count in section.items():
            if severity not in SEVERITIES or not isinstance(count, int) or count < 1:
                raise PolicyError(f"{key}.{severity} must be a known severity with a count of 1 or more.")
            policy[key][severity] = count
    score = data.get("max_risk_score", 100)
    if not isinstance(score, int) or not 0 <= score <= 100:
        raise PolicyError("max_risk_score must be a whole number from 0 to 100.")
    policy["max_risk_score"] = score
    policy["block_categories"] = [str(c) for c in data.get("block_categories") or []]
    policy["baseline_mode"] = bool(data.get("baseline_mode", False))
    policy["require_all_engines"] = bool(data.get("require_all_engines", False))
    for entry in data.get("ignore") or []:
        if not isinstance(entry, dict) or not entry.get("reason") or not (entry.get("rule") or entry.get("fingerprint")):
            raise PolicyError("Every ignore entry needs a reason, plus a rule or a fingerprint.")
        expires = entry.get("expires")
        if expires is not None and not isinstance(expires, dt.date):
            raise PolicyError("ignore.expires must be a date like 2027-06-30.")
        policy["ignore"].append({
            "rule": str(entry.get("rule", "")), "fingerprint": str(entry.get("fingerprint", "")),
            "path": str(entry.get("path", "*")), "reason": str(entry["reason"]), "expires": expires,
        })
    return policy


def merge(findings: list[Finding]) -> list[Finding]:
    """Two engines often report the same problem. Keep one row and record who agreed."""
    # Same place + same category = same problem, as far as a reader is concerned.
    groups: dict[tuple, list[Finding]] = {}
    for finding in findings:
        finding.finalize()
        groups.setdefault((finding.file.lower(), finding.line, finding.category), []).append(finding)

    kept_all: list[Finding] = []
    for group in groups.values():
        engines = sorted({f.engine for f in group})
        # Our own rules carry the clearest advice, so they lead when present. The other engine's
        # matches are folded in as agreement instead of being shown as extra rows.
        lead = "agentgate" if "agentgate" in engines else engines[0]
        top = max(group, key=lambda f: SEVERITY_RANK[f.severity]).severity
        by_rule: dict[str, Finding] = {}
        for finding in group:
            if finding.engine == lead:
                by_rule.setdefault(finding.rule_id, finding)
        for finding in by_rule.values():
            finding.engines = engines
            finding.severity = top
            kept_all.append(finding)
    ordered = sorted(kept_all, key=lambda f: (-SEVERITY_RANK[f.severity], f.file, f.line))
    # After merging, two rows can still describe the same text (e.g. on line 0 of a tool).
    unique: dict[str, Finding] = {}
    for finding in ordered:
        if finding.fingerprint in unique:
            unique[finding.fingerprint].engines = sorted(set(unique[finding.fingerprint].engines) | set(finding.engines))
        else:
            unique[finding.fingerprint] = finding
    return list(unique.values())


def apply_ignores(findings: list[Finding], policy: dict, today: dt.date | None = None) -> list[str]:
    today = today or dt.date.today()
    notes = []
    for entry in policy["ignore"]:
        if entry["expires"] and entry["expires"] < today:
            notes.append(f"Ignore rule for {entry['rule'] or entry['fingerprint']} expired on {entry['expires']} and no longer applies.")
            continue
        for finding in findings:
            hit = (entry["fingerprint"] and entry["fingerprint"] == finding.fingerprint) or (
                entry["rule"] and entry["rule"] == finding.rule_id and fnmatch.fnmatch(finding.file, entry["path"]))
            if hit:
                finding.suppressed, finding.suppress_reason = True, entry["reason"]
    return notes


def risk_score(findings: list[Finding]) -> int:
    total = sum(_WEIGHTS[f.severity] for f in findings if not f.suppressed)
    return min(100, total)


def compare(findings: list[Finding], previous: dict | None) -> dict:
    """What changed since the previous scan of the same target."""
    if not previous:
        for finding in findings:
            finding.status = "new"
        return {"has_previous": False, "new": len(findings), "fixed": [], "unchanged": 0}
    before = {f["fingerprint"]: f for f in previous.get("findings", [])}
    now = {f.fingerprint for f in findings}
    for finding in findings:
        finding.status = "unchanged" if finding.fingerprint in before else "new"
    fixed = [
        {"title": f["title"], "file": f["file"], "severity": f["severity"], "rule_id": f["rule_id"]}
        for fp, f in before.items() if fp not in now
    ]
    return {
        "has_previous": True, "previous_id": previous["id"], "previous_verdict": previous.get("verdict"),
        "previous_score": previous.get("score"),
        "new": sum(1 for f in findings if f.status == "new"),
        "fixed": fixed, "unchanged": sum(1 for f in findings if f.status == "unchanged"),
    }


def decide(findings: list[Finding], engines: list[EngineRun], policy: dict, score: int, has_previous: bool) -> dict:
    """Apply the policy. Returns the verdict and every reason behind it, in plain words."""
    counted = [f for f in findings if not f.suppressed]
    baseline = policy["baseline_mode"] and has_previous
    if baseline:
        counted = [f for f in counted if f.status == "new"]
    counts = {s: sum(1 for f in counted if f.severity == s) for s in SEVERITIES}
    fail, warn = [], []
    scope = "new " if baseline else ""

    for severity in SEVERITIES:
        limit = policy["fail_on"].get(severity)
        if limit and counts[severity] >= limit:
            fail.append(f"{counts[severity]} {scope}{severity} finding(s); the policy allows fewer than {limit}.")
    for category in policy["block_categories"]:
        hits = sum(1 for f in counted if f.category == category)
        if hits:
            fail.append(f"{hits} {scope}finding(s) in blocked category '{category}'.")
    if not baseline and score > policy["max_risk_score"]:
        fail.append(f"Risk score {score} is above the policy maximum of {policy['max_risk_score']}.")
    broken = [e.name for e in engines if e.status != "ok"]
    if broken:
        message = f"Engine(s) did not run: {', '.join(broken)}. Coverage is incomplete."
        (fail if policy["require_all_engines"] else warn).append(message)
    for severity in SEVERITIES:
        limit = policy["warn_on"].get(severity)
        if limit and counts[severity] >= limit and not policy["fail_on"].get(severity, 10**9) <= counts[severity]:
            warn.append(f"{counts[severity]} {scope}{severity} finding(s).")

    verdict = "fail" if fail else "warn" if warn else "pass"
    return {"verdict": verdict, "fail_reasons": fail, "warn_reasons": warn, "counted": counts, "baseline_applied": baseline}


def to_sarif(report: dict) -> dict:
    """SARIF is the standard format GitHub code scanning and most IDEs read."""
    level = {"critical": "error", "high": "error", "medium": "warning", "low": "note", "info": "note"}
    rules, results = {}, []
    for finding in report.get("findings", []):
        rules.setdefault(finding["rule_id"], {
            "id": finding["rule_id"], "name": finding["title"],
            "shortDescription": {"text": finding["title"]},
            "fullDescription": {"text": finding["explanation"] or finding["title"]},
            "help": {"text": finding["remediation"] or ""},
        })
        result = {
            "ruleId": finding["rule_id"], "level": level[finding["severity"]],
            "message": {"text": f"{finding['title']}. {finding['explanation']}".strip()},
            "partialFingerprints": {"agentgate/v1": finding["fingerprint"]},
            "locations": [{"physicalLocation": {
                "artifactLocation": {"uri": finding["file"] or "unknown"},
                "region": {"startLine": max(1, finding["line"])},
            }}],
        }
        if finding["suppressed"]:
            result["suppressions"] = [{"kind": "external", "justification": finding["suppress_reason"]}]
        results.append(result)
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
        "runs": [{"tool": {"driver": {"name": "AgentGate", "version": "1.0", "rules": list(rules.values())}}, "results": results}],
    }


def badge_svg(verdict: str | None) -> str:
    text, color = {
        "pass": ("passed", "#1a7f37"), "warn": ("passed with warnings", "#9a6700"), "fail": ("failed", "#cf222e"),
    }.get(verdict or "", ("no result", "#6e7781"))
    left, right = 78, 12 + len(text) * 7
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{left + right}" height="20" role="img" aria-label="AgentGate: {text}">'
        f'<rect width="{left}" height="20" fill="#24292f"/><rect x="{left}" width="{right}" height="20" fill="{color}"/>'
        '<g fill="#fff" font-family="Verdana,Geneva,sans-serif" font-size="11" text-anchor="middle">'
        f'<text x="{left / 2}" y="14">AgentGate</text><text x="{left + right / 2}" y="14">{text}</text></g></svg>'
    )
