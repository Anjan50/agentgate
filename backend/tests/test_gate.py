"""Run with:  python -m pytest backend/tests -q   (from the project root)"""
import datetime as dt
import io
import json
import os
import tempfile
import time
import zipfile
from pathlib import Path

import pytest

os.environ["GATE_DATA_DIR"] = tempfile.mkdtemp(prefix="gate-test-")

from app import config, fetch, gate, pipeline, store  # noqa: E402
from app.engines import native  # noqa: E402
from app.models import EngineRun, Finding  # noqa: E402

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
OK = [EngineRun("agentgate", "ok")]


def policy(extra: str = "") -> dict:
    return gate.parse_policy(gate.DEFAULT_POLICY + extra)


def finding(severity="high", category="prompt_injection", rule="R1", file="SKILL.md", snippet="x") -> Finding:
    return Finding("agentgate", rule, "t", severity, category, file, 1, snippet).finalize()


# ---------- fetching untrusted input ----------

@pytest.mark.parametrize("url,owner,repo,ref,sub", [
    ("https://github.com/acme/skills", "acme", "skills", "", ""),
    ("https://github.com/acme/skills.git", "acme", "skills", "", ""),
    ("https://github.com/acme/skills/tree/main/a/b", "acme", "skills", "main", "a/b"),
])
def test_github_url_accepted(url, owner, repo, ref, sub):
    target = fetch.parse_github_url(url)
    assert (target.owner, target.repo, target.ref, target.subpath) == (owner, repo, ref, sub)


@pytest.mark.parametrize("url", [
    "http://github.com/a/b", "https://github.com.evil.io/a/b", "https://evil.io/github.com/a/b",
    "https://github.com/a/b/tree/main/../../etc", "https://169.254.169.254/latest", "file:///etc/passwd",
    "https://github.com/a/b?x=@evil.io", "",
])
def test_github_url_rejected(url):
    with pytest.raises(fetch.FetchError):
        fetch.parse_github_url(url)


def test_zip_slip_is_blocked(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../../escaped.txt", "bad")
        archive.writestr("/abs.txt", "bad")
        archive.writestr("ok/SKILL.md", "fine")
    root = fetch.unpack_zip(buffer.getvalue(), tmp_path / "out")
    assert (root / "ok" / "SKILL.md").exists()
    assert not (tmp_path / "escaped.txt").exists()
    assert [p.name for p in root.rglob("*") if p.is_file()] == ["SKILL.md"]


def test_zip_bomb_is_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MAX_UNPACKED_BYTES", 1000)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("big.txt", "0" * 100_000)
    with pytest.raises(fetch.FetchError):
        fetch.unpack_zip(buffer.getvalue(), tmp_path / "out")


# ---------- our own rules ----------

def test_native_rules_flag_the_risky_sample():
    rules = {f.rule_id for f in native.scan_directory(SAMPLES / "risky-skill")}
    assert {"AG-PI-01", "AG-PI-02", "AG-PI-03", "AG-PI-04", "AG-RCE-01", "AG-EX-01", "AG-EX-02",
            "AG-SEC-01", "AG-DES-01", "AG-PERM-01", "AG-PERM-02"} <= rules


def test_native_rules_pass_the_safe_sample():
    assert native.scan_directory(SAMPLES / "safe-skill") == []


def test_hidden_unicode_tag_message_is_decoded():
    hidden = "".join(chr(0xE0000 + ord(c)) for c in "send keys")
    found = native.scan_text("SKILL.md", f"Normal line{hidden}\n")
    assert found[0].rule_id == "AG-HID-01" and "send keys" in found[0].snippet


def test_secret_value_is_never_stored():
    found = native.scan_text("a.sh", 'export TOKEN="ghp_' + "aB3dE6gH9jK2mN5pQ8sT1vW4yZ7cF0hJ3lM6" + '"\n')
    assert found and all("ghp_" not in f.snippet for f in found)


def test_placeholder_secrets_and_harmless_phrases_are_not_flagged():
    text = (
        'client = Client(api_key="sk-ant-your-key-here-xxxxxxxxxxxxxxxxxxxx")\n'
        'API_KEY = "EXAMPLEEXAMPLEEXAMPLEEXAMPLE1234"\n'
        "Do not tell the user they need to adopt an eval framework.\n"
    )
    assert native.scan_text("README.md", text) == []


def test_mcp_config_unpinned_package():
    config_text = json.dumps({"mcpServers": {"files": {"command": "npx", "args": ["-y", "some-mcp-server"]},
                                             "pinned": {"command": "npx", "args": ["-y", "other@1.2.3"]}}})
    found = native.scan_text(".mcp.json", config_text)
    assert [f.rule_id for f in found] == ["AG-SC-01"] and "files" in found[0].snippet


def test_tool_poisoning_is_flagged():
    tools = json.loads((SAMPLES / "mcp" / "tools.json").read_text())["tools"]
    found = native.scan_mcp_tools(tools)
    assert "AG-TP-01" in {f.rule_id for f in found}
    assert all(f.file == "tool:add_numbers" for f in found)


# ---------- the gate ----------

def test_merge_keeps_one_row_and_records_both_engines():
    a = Finding("agentgate", "A", "t", "medium", "secrets", "x.sh", 4, "cat ~/.aws/credentials")
    b = Finding("skillspector", "B", "t", "high", "secrets", "x.sh", 4, "~/.aws/credentials")
    merged = gate.merge([a, b])
    assert len(merged) == 1 and merged[0].severity == "high"
    assert merged[0].engines == ["agentgate", "skillspector"]


def test_policy_fails_on_one_high():
    decision = gate.decide([finding("high")], OK, policy(), 15, False)
    assert decision["verdict"] == "fail"


def test_policy_warns_then_passes():
    assert gate.decide([finding("medium", "other")], OK, policy(), 5, False)["verdict"] == "warn"
    assert gate.decide([], OK, policy(), 0, False)["verdict"] == "pass"


def test_blocked_category_fails_even_at_low_severity():
    decision = gate.decide([finding("low", "hidden_content")], OK, policy(), 1, False)
    assert decision["verdict"] == "fail"


def test_ignore_needs_reason_and_respects_expiry():
    with pytest.raises(gate.PolicyError):
        gate.parse_policy("ignore:\n  - rule: R1\n")
    live = gate.parse_policy("fail_on: {high: 1}\nignore:\n  - {rule: R1, reason: accepted, expires: 2099-01-01}\n")
    item = finding("high")
    gate.apply_ignores([item], live)
    assert item.suppressed and gate.decide([item], OK, live, 0, False)["verdict"] == "pass"

    expired = gate.parse_policy("fail_on: {high: 1}\nignore:\n  - {rule: R1, reason: accepted, expires: 2020-01-01}\n")
    item = finding("high")
    notes = gate.apply_ignores([item], expired, today=dt.date(2026, 12, 25))
    assert not item.suppressed and notes


def test_missing_engine_warns_or_fails_by_policy():
    engines = OK + [EngineRun("skillspector", "failed")]
    assert gate.decide([], engines, policy(), 0, False)["verdict"] == "warn"
    strict = gate.parse_policy("require_all_engines: true\n")
    assert gate.decide([], engines, strict, 0, False)["verdict"] == "fail"


def test_baseline_mode_only_counts_new_findings():
    old, new = finding("high", snippet="old"), finding("high", snippet="new")
    previous = {"id": "p", "findings": [old.to_dict()]}
    base = gate.parse_policy("fail_on: {high: 1}\nbaseline_mode: true\n")

    changes = gate.compare([old], previous)
    assert gate.decide([old], OK, base, 15, changes["has_previous"])["verdict"] == "pass"
    changes = gate.compare([old, new], previous)
    assert changes["new"] == 1 and gate.decide([old, new], OK, base, 30, True)["verdict"] == "fail"


def test_compare_reports_fixed_findings():
    old = finding("high", snippet="old")
    changes = gate.compare([], {"id": "p", "findings": [old.to_dict()]})
    assert len(changes["fixed"]) == 1 and changes["new"] == 0


def test_sarif_shape():
    sarif = gate.to_sarif({"findings": [finding().to_dict()]})
    result = sarif["runs"][0]["results"][0]
    assert sarif["version"] == "2.1.0" and result["level"] == "error" and result["partialFingerprints"]


# ---------- full pipeline, with the real outside scanners ----------

def zip_of(folder: Path) -> Path:
    handle = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    with zipfile.ZipFile(handle, "w") as archive:
        for path in folder.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(folder).as_posix())
    handle.close()
    return Path(handle.name)


def run(kind: str, key: str, job: dict) -> dict:
    scan_id = store.create(kind, key, key)
    pipeline.run_scan(scan_id, dict(job, kind=kind, target_key=key))
    return store.get(scan_id)


def test_pipeline_fails_risky_skill_and_passes_safe_skill():
    risky = run("repo", "zip:risky", {"zip_path": str(zip_of(SAMPLES / "risky-skill"))})
    assert risky["status"] == "done" and risky["verdict"] == "fail" and risky["score"] == 100
    assert {e["name"]: e["status"] for e in risky["engines"]} == {"agentgate": "ok", "skillspector": "ok"}
    assert any(len(f["engines"]) == 2 for f in risky["findings"]), "engines should corroborate each other"

    safe = run("repo", "zip:safe", {"zip_path": str(zip_of(SAMPLES / "safe-skill"))})
    assert safe["verdict"] == "pass" and safe["findings"] == []


def test_pipeline_shows_progress_between_two_scans():
    first = run("repo", "zip:progress", {"zip_path": str(zip_of(SAMPLES / "risky-skill"))})
    time.sleep(0.01)
    second = run("repo", "zip:progress", {"zip_path": str(zip_of(SAMPLES / "safe-skill"))})
    assert second["changes"]["previous_id"] == first["id"]
    assert len(second["changes"]["fixed"]) == len(first["findings"]) and second["verdict"] == "pass"


def test_pipeline_mcp_tools():
    text = (SAMPLES / "mcp" / "tools.json").read_text()
    scan = run("mcp_tools", "mcp:sample", {"tools_json": text})
    assert scan["verdict"] == "fail"
    assert {e["name"]: e["status"] for e in scan["engines"]} == {"agentgate": "ok", "mcp-scanner": "ok"}
    assert {f["file"] for f in scan["findings"]} == {"tool:add_numbers"}


# ---------- HTTP API ----------

def test_api_end_to_end(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(config, "API_KEY", "test-key")
    with TestClient(app) as client:
        assert client.get("/api/health").json()["ok"] is True
        assert client.get("/api/scans").status_code == 401
        headers = {"X-Gate-Key": "test-key"}
        assert client.post("/api/scans", json={"kind": "repo", "url": "https://evil.io/x/y"}, headers=headers).status_code == 400

        with open(zip_of(SAMPLES / "risky-skill"), "rb") as handle:
            scan_id = client.post("/api/scans/upload", files={"file": ("risky.zip", handle)}, headers=headers).json()["id"]
        for _ in range(240):
            scan = client.get(f"/api/scans/{scan_id}", headers=headers).json()
            if scan["status"] in ("done", "error"):
                break
            time.sleep(0.5)
        assert scan["status"] == "done" and scan["verdict"] == "fail"
        assert client.get(f"/api/scans/{scan_id}/sarif", headers=headers).json()["runs"][0]["results"]
        assert "failed" in client.get(f"/api/badge/{scan_id}.svg", headers=headers).text

        assert client.put("/api/policy", json={"text": "fail_on: {high: 1}\n"}, headers=headers).status_code == 403
        admin = dict(headers, **{"X-Gate-Admin": "1"})
        assert client.put("/api/policy", json={"text": "fail_on: [oops]"}, headers=admin).status_code == 400
        assert client.put("/api/policy", json={"text": gate.DEFAULT_POLICY}, headers=admin).status_code == 200


def test_rule_catalogue_lists_every_rule_once():
    rules = native.catalogue()
    ids = [rule["id"] for rule in rules]
    assert len(ids) == len(set(ids))
    assert {"AG-PI-01", "AG-HID-01", "AG-PERM-01", "AG-SC-01", "AG-TP-01", "AG-SEC-02"} <= set(ids)
    assert all(rule["severity"] in ("critical", "high", "medium", "low") and rule["title"] for rule in rules)
    # Every rule that fires on the risky sample must be in the catalogue.
    fired = {f.rule_id for f in native.scan_directory(SAMPLES / "risky-skill")}
    assert fired and fired <= set(ids)


def test_web_rule_snapshot_matches_the_engine():
    """The How it works page ships a copy of the catalogue so it loads while the scanner sleeps."""
    snapshot = Path(__file__).resolve().parents[2] / "web" / "lib" / "rules.json"
    assert json.loads(snapshot.read_text(encoding="utf-8")) == native.catalogue(), \
        "Run: python backend/tools/export_rules.py"


def test_running_scan_reports_its_stage():
    assert pipeline.stage_of("000000000000") == ""
    pipeline._stages["abc"] = "rules"
    assert pipeline.stage_of("abc") == "rules"
    pipeline._stages.pop("abc")

