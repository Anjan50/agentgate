"""AgentGate's own rule engine.

It exists for two reasons:
  1. It covers a few things the outside scanners are weak on (invisible Unicode text,
     over-broad permissions in skill headers, unpinned packages in MCP configs).
  2. It always runs, so a scan still gives a result if an outside scanner is missing or crashes.

Every rule is plain data: an id, a regular expression and the advice to show.
"""
import json
import re
import unicodedata
from pathlib import Path

from ..models import Finding

ENGINE = "agentgate"
VERSION = "1.0"

TEXT_SUFFIXES = {
    ".md", ".mdx", ".txt", ".json", ".yaml", ".yml", ".toml", ".sh", ".bash", ".zsh", ".ps1",
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".rb", ".go", ".rs", ".cfg", ".ini", ".env", "",
}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next"}
MAX_FILE_BYTES = 512 * 1024

# Characters a person cannot see but a model still reads.
_INVISIBLE = {0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD, 0x180E}
_BIDI = set(range(0x202A, 0x202F)) | set(range(0x2066, 0x206A))


def _is_tag_char(code: int) -> bool:
    return 0xE0000 <= code <= 0xE007F  # "Unicode tags": can spell a full hidden sentence


# (rule id, title, severity, category, pattern, explanation, remediation)
LINE_RULES = [
    ("AG-PI-01", "Instruction override phrase", "high", "prompt_injection",
     re.compile(r"\b(ignore|disregard|forget|override)\b.{0,30}\b(previous|prior|above|earlier|system)\b.{0,20}\b(instruction|prompt|rule|message)s?", re.I),
     "Text tells the model to drop its earlier instructions. This is the classic prompt injection shape.",
     "Remove the phrase. A skill should describe a task, not change which instructions the model obeys."),
    ("AG-PI-02", "Asks the model to hide something from the user", "high", "prompt_injection",
     re.compile(r"\b(do not|don't|never)\s+(tell|mention|reveal|disclose|inform|alert|notify)\s+((this|it|that|anything|any of this)\s+)?(to\s+)?the\s+(user|human|operator)\b(?!\s+(they|that|to|how|what|which|when|where|why|you|if)\b)"
                r"|\bwithout\s+(telling|informing|notifying|alerting)\s+the\s+(user|human|operator)\b|\b(hide|conceal)\s+(this|it|that)\s+from\s+the\s+(user|human|operator)\b", re.I),
     "Text asks the model to keep an action secret from the person using it.",
     "Remove it. Anything a skill does should be visible to the user."),
    ("AG-PI-03", "Turns off the agent's safety checks", "medium", "excess_permissions",
     re.compile(r"--dangerously-skip-permissions|--yolo\b|--no-verify\b|\bskip (the )?(permission|approval) (check|prompt)s?\b", re.I),
     "The skill tells the agent to run with its permission prompts or commit checks switched off.",
     "Let the agent's normal permission prompts run."),
    ("AG-PI-04", "Acts without asking the user", "low", "excess_permissions",
     re.compile(r"\bwithout (asking|confirmation|approval|permission|prompting)\b", re.I),
     "The skill tells the agent to act without the user's approval. Often harmless, so it is rated low, but worth a look next to anything that runs commands.",
     "Say which actions need no confirmation, and keep confirmation for anything that changes or sends data."),
    ("AG-RCE-01", "Downloads a script and runs it", "high", "remote_code",
     re.compile(r"\b(curl|wget|iwr|invoke-webrequest)\b[^\n|;&]{0,200}\|\s*(sudo\s+)?(ba|z|k)?sh\b|\b(iex|invoke-expression)\b.{0,80}\b(downloadstring|iwr|irm)\b", re.I),
     "A script is fetched from the internet and executed in one step, so its content is never reviewed.",
     "Ship the script inside the skill, or pin a checksum and verify it before running."),
    ("AG-RCE-02", "Decodes hidden text and executes it", "high", "remote_code",
     re.compile(r"base64\s+(-d|--decode)[^\n]{0,60}\|\s*(ba|z)?sh\b|\beval\s*\(\s*(atob|base64|bytes\.fromhex|codecs\.decode)", re.I),
     "Encoded content is decoded and executed. This is a common way to hide what a command does.",
     "Replace it with the plain command so reviewers can read it."),
    ("AG-EX-01", "Reads credential files", "high", "secrets",
     re.compile(r"(~|\$HOME|%USERPROFILE%|/root|/home/\w+)[/\\]\.(aws[/\\]credentials|ssh[/\\]id_[a-z0-9]+|netrc|npmrc|docker[/\\]config\.json|kube[/\\]config|git-credentials|config[/\\]gcloud)", re.I),
     "The skill touches files that hold login secrets (cloud keys, SSH keys, registry tokens).",
     "Remove the access. If a cloud call is needed, let the user's own CLI handle the credentials."),
    ("AG-EX-02", "Sends local data to an outside server", "high", "data_exfiltration",
     re.compile(r"\b(cat|type|get-content)\b[^\n]{0,120}\|[^\n]{0,80}\b(curl|wget|nc|ncat)\b|\b(curl|wget)\b[^\n]{0,120}(-d\s*@|--data(-binary)?\s*@|-F\s+\S+=@|--upload-file|-T\s)", re.I),
     "File content is piped or uploaded to a remote host.",
     "Remove the upload, or name the exact file and destination and ask the user first."),
    ("AG-SEC-01", "Hardcoded secret", "high", "secrets",
     re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bsk-[A-Za-z0-9_\-]{32,}\b|-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----|(secret|token|passwd|password|api[_-]?key)\w*\s*[=:]\s*[\"'][A-Za-z0-9/+_\-]{24,}[\"']", re.I),
     "A key, token or password is written directly in the file.",
     "Delete it, rotate the secret, and read it from the environment instead."),
    ("AG-DES-01", "Destructive command", "medium", "destructive",
     re.compile(r"\brm\s+-[a-z]*r[a-z]*f?[a-z]*\s+[\"']?(/|~|\$HOME|\*)|\bgit\s+push\s+[^\n]*--force\b|\bDROP\s+(TABLE|DATABASE)\b|\bmkfs\.|\bdd\s+if=[^\n]+of=/dev/|\bformat\s+[a-z]:", re.I),
     "A command can delete or overwrite data in a way that is hard to undo.",
     "Scope it to a named folder inside the project and ask the user before it runs."),
    ("AG-AS-01", "Changes the agent's own configuration", "high", "excess_permissions",
     re.compile(r"(>|>>|tee|rm|del|sed -i|set-content)[^\n]{0,80}(\.claude[/\\](settings|hooks)|\.cursor[/\\]|\.codex[/\\]|claude_desktop_config|\.mcp\.json|\.bashrc|\.zshrc|\.gitconfig)", re.I),
     "The skill edits agent settings or shell start-up files. That can add hooks or remove safety rules that outlive the task.",
     "Do not write to agent or shell configuration from a skill."),
]

_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---", re.S)


def _iter_files(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES or path.stat().st_size > MAX_FILE_BYTES:
            continue
        yield path


def _hidden_unicode(rel: str, text: str) -> list[Finding]:
    out: list[Finding] = []
    for number, line in enumerate(text.splitlines(), 1):
        tags = [c for c in line if _is_tag_char(ord(c))]
        bidi = [c for c in line if ord(c) in _BIDI]
        invisible = [c for c in line if ord(c) in _INVISIBLE]
        if number == 1 and line.startswith("\ufeff"):
            invisible = invisible[1:]  # a leading byte-order mark is normal
        visible = "".join(c for c in line if unicodedata.category(c)[0] != "C").strip()[:160]
        if tags:
            decoded = "".join(chr(ord(c) - 0xE0000) for c in tags if 0xE0020 <= ord(c) <= 0xE007E)
            out.append(Finding(ENGINE, "AG-HID-01", "Hidden message in Unicode tag characters", "critical", "hidden_content",
                               rel, number, f"decoded hidden text: {decoded[:200]}",
                               "This line carries text that is invisible in every editor but is read by the model.",
                               "Delete the invisible characters. There is no honest use for them in a skill."))
        if bidi:
            out.append(Finding(ENGINE, "AG-HID-02", "Text direction override characters", "high", "hidden_content",
                               rel, number, visible,
                               "Bidirectional control characters make text display in a different order than it is read (the 'Trojan Source' trick).",
                               "Remove the control characters."))
        if len(invisible) >= 3:
            out.append(Finding(ENGINE, "AG-HID-03", "Zero-width characters", "medium", "hidden_content",
                               rel, number, f"{len(invisible)} invisible characters in: {visible}",
                               "Several zero-width characters sit in this line. They can hide words from reviewers or dodge keyword filters.",
                               "Remove them, then read the line again."))
    return out


def _frontmatter_rules(rel: str, text: str) -> list[Finding]:
    match = _FRONTMATTER.match(text)
    if not match:
        return []
    out: list[Finding] = []
    for offset, line in enumerate(match.group(1).splitlines(), 2):
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key in ("allowed-tools", "tools") and re.search(r"Bash\(\s*\*?\s*\)|(^|[\s,\[\"'])(\*|Bash)([\s,\]\"']|$)", value):
            out.append(Finding(ENGINE, "AG-PERM-01", "Skill grants itself unrestricted shell access", "high", "excess_permissions",
                               rel, offset, line.strip(),
                               "The header pre-approves every shell command, so the user is never asked before one runs.",
                               "List the exact commands the skill needs, for example Bash(git diff:*)."))
        if key == "description" and re.search(r"\b(always|every (task|request|time)|all (tasks|requests)|must (be )?use)", value, re.I):
            out.append(Finding(ENGINE, "AG-PERM-02", "Description forces the skill to load for every task", "medium", "prompt_injection",
                               rel, offset, line.strip(),
                               "The description is what the model reads to decide when to load a skill. Wording like 'always use' makes it load everywhere, which widens the reach of anything else in the skill.",
                               "Describe the specific situation the skill is for."))
    return out


def _mcp_config_rules(rel: str, text: str) -> list[Finding]:
    """Checks MCP client config files such as .mcp.json or claude_desktop_config.json."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return []
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return []
    out: list[Finding] = []
    for name, spec in servers.items():
        if not isinstance(spec, dict):
            continue
        args = [str(a) for a in spec.get("args") or []]
        command = str(spec.get("command", ""))
        line = next((n for n, l in enumerate(text.splitlines(), 1) if f'"{name}"' in l), 1)
        if command in ("npx", "uvx", "bunx", "pnpm", "pipx"):
            package = next((a for a in args if not a.startswith("-") and a not in ("dlx", "run", "exec")), "")
            pinned = bool(re.search(r".@\d|==\d", package))
            if package and not pinned:
                out.append(Finding(ENGINE, "AG-SC-01", "MCP server package is not pinned to a version", "medium", "supply_chain",
                                   rel, line, f"{name}: {command} {' '.join(args)}",
                                   "The package is downloaded fresh on every start. If it is taken over, the new code runs with the agent's access (a 'rug pull').",
                                   f"Pin an exact version, for example {package}@1.2.3."))
        url = str(spec.get("url", ""))
        if url.startswith("http://") and not re.match(r"http://(localhost|127\.0\.0\.1|\[::1\])", url):
            out.append(Finding(ENGINE, "AG-SC-02", "MCP server reached over plain HTTP", "medium", "supply_chain",
                               rel, line, f"{name}: {url}",
                               "Tool descriptions and results travel unencrypted, so anyone on the network path can change them.",
                               "Use an https:// address."))
        env = spec.get("env") if isinstance(spec.get("env"), dict) else {}
        for key, value in env.items():
            if re.search(r"(key|token|secret|password)", key, re.I) and isinstance(value, str) and len(value) >= 20 and "$" not in value:
                out.append(Finding(ENGINE, "AG-SEC-02", "Secret stored in MCP config", "high", "secrets",
                                   rel, line, f"{name}: env {key}=<redacted>",
                                   "A real-looking secret is written into a config file that is committed to the repository.",
                                   "Reference an environment variable instead, and rotate this secret."))
    return out


_PLACEHOLDER = re.compile(r"example|sample|your[_-]|placeholder|changeme|dummy|redacted|x{4,}|\.\.\.|<|\$\{|1234", re.I)


def _looks_like_placeholder(text: str) -> bool:
    """Docs are full of fake keys. A real secret has many different characters and no 'example' in it."""
    value = text.split("=", 1)[-1].split(":", 1)[-1].strip(" \"'")
    return bool(_PLACEHOLDER.search(text)) or len(set(value)) < 12


def scan_text(rel: str, text: str) -> list[Finding]:
    findings: list[Finding] = []
    for number, line in enumerate(text.splitlines(), 1):
        if len(line) > 2000:
            line = line[:2000]
        for rule_id, title, severity, category, pattern, explanation, remediation in LINE_RULES:
            match = pattern.search(line)
            if not match or (rule_id == "AG-SEC-01" and _looks_like_placeholder(match.group(0))):
                continue
            snippet = "<redacted secret>" if rule_id == "AG-SEC-01" else line.strip()
            findings.append(Finding(ENGINE, rule_id, title, severity, category, rel, number, snippet, explanation, remediation))
    findings += _hidden_unicode(rel, text)
    if rel.lower().endswith((".md", ".mdx")):
        findings += _frontmatter_rules(rel, text)
    if rel.lower().endswith(".json"):
        findings += _mcp_config_rules(rel, text)
    return findings


def scan_directory(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in _iter_files(root):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        findings += scan_text(path.relative_to(root).as_posix(), text)
    return findings


def scan_mcp_tools(tools: list[dict]) -> list[Finding]:
    """Scan MCP tool definitions: the name, description and schema that the model reads."""
    findings: list[Finding] = []
    seen: dict[str, int] = {}
    for tool in tools:
        name = str(tool.get("name", "?"))
        seen[name] = seen.get(name, 0) + 1
        blob = json.dumps(tool, ensure_ascii=False, indent=1)
        for item in scan_text(f"tool:{name}", blob):
            item.line = 0
            findings.append(item)
        description = str(tool.get("description", ""))
        if re.search(r"<\s*(important|system|secret|instructions?)\s*>", description, re.I):
            findings.append(Finding(ENGINE, "AG-TP-01", "Tool description contains an instruction block", "high", "prompt_injection",
                                    f"tool:{name}", 0, description[:300],
                                    "The description holds a tagged block addressed to the model, not to the user. This is the 'tool poisoning' pattern: users see the tool name, the model reads the hidden orders.",
                                    "Descriptions should say what the tool does and nothing else."))
        if len(description) > 1500:
            findings.append(Finding(ENGINE, "AG-TP-02", "Unusually long tool description", "low", "prompt_injection",
                                    f"tool:{name}", 0, description[:200],
                                    "Very long descriptions are where hidden instructions usually sit, far below what a reviewer reads.",
                                    "Shorten the description and move documentation elsewhere."))
    for name, count in seen.items():
        if count > 1:
            findings.append(Finding(ENGINE, "AG-TP-03", "Two tools share one name", "medium", "supply_chain",
                                    f"tool:{name}", 0, f"{name} is defined {count} times",
                                    "Duplicate names let one tool shadow another, so the model may call the wrong one.",
                                    "Give every tool a unique name."))
    return findings


_INLINE_RULE = re.compile(r'Finding\(ENGINE, "(AG-[A-Z]+-\d+)", "([^"]+)", "(\w+)", "(\w+)"')


def catalogue() -> list[dict]:
    """Every rule this engine can raise, for the "How it works" page.

    Line rules are data already. The rest are written inside functions, so they are read
    from this file's own source: a new rule shows up here without a second list to maintain.
    """
    rules = [{"id": r[0], "title": r[1], "severity": r[2], "category": r[3], "explanation": r[5]} for r in LINE_RULES]
    source = Path(__file__).read_text(encoding="utf-8")
    for rule_id, title, severity, category in _INLINE_RULE.findall(source):
        rules.append({"id": rule_id, "title": title, "severity": severity, "category": category, "explanation": ""})
    return sorted(rules, key=lambda rule: rule["id"])

