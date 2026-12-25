"""One shared shape for findings, whichever engine produced them."""
import hashlib
from dataclasses import asdict, dataclass, field

SEVERITIES = ["critical", "high", "medium", "low", "info"]
SEVERITY_RANK = {name: rank for rank, name in enumerate(reversed(SEVERITIES))}  # info=0 .. critical=4

# Our categories. Every engine's own labels are mapped onto these.
CATEGORIES = {
    "prompt_injection": "Prompt injection",
    "data_exfiltration": "Data exfiltration",
    "secrets": "Secrets and credentials",
    "remote_code": "Remote code execution",
    "destructive": "Destructive action",
    "excess_permissions": "Excessive permissions",
    "hidden_content": "Hidden content",
    "supply_chain": "Supply chain",
    "other": "Other",
}


def normalize_severity(value: str | None) -> str:
    value = (value or "").strip().lower()
    if value in SEVERITY_RANK:
        return value
    return {"safe": "info", "none": "info", "unknown": "low", "warning": "medium", "error": "high"}.get(value, "low")


@dataclass
class Finding:
    engine: str
    rule_id: str
    title: str
    severity: str
    category: str
    file: str = ""
    line: int = 0
    snippet: str = ""
    explanation: str = ""
    remediation: str = ""
    engines: list[str] = field(default_factory=list)
    fingerprint: str = ""
    suppressed: bool = False
    suppress_reason: str = ""
    status: str = ""  # "new" or "unchanged" once compared with the previous scan

    def finalize(self) -> "Finding":
        self.severity = normalize_severity(self.severity)
        if self.category not in CATEGORIES:
            self.category = "other"
        self.snippet = (self.snippet or "").strip()[:400]
        if not self.engines:
            self.engines = [self.engine]
        # The fingerprint must survive unrelated edits, so it leaves out the line number.
        # That is what lets us say "this finding was already there last time".
        basis = "|".join([self.category, self.file.lower(), " ".join(self.snippet.split())[:160] or self.rule_id])
        self.fingerprint = hashlib.sha256(basis.encode("utf-8", "replace")).hexdigest()[:16]
        return self

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class EngineRun:
    """What one engine did, so the report can say honestly when an engine was skipped or failed."""
    name: str
    status: str  # ok | skipped | failed
    version: str = ""
    seconds: float = 0.0
    findings: int = 0
    detail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)
