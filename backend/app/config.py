"""All settings come from environment variables, so the same code runs on a laptop and on EC2."""
import os
import shutil
import sys
from pathlib import Path


def _load_env_file() -> None:
    """Read backend/.env (KEY=VALUE lines) if it exists. Real environment variables win."""
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


_load_env_file()


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _find_tool(name: str) -> str | None:
    """Find a scanner CLI: first next to the running Python (same venv), then on PATH."""
    here = Path(sys.executable).parent
    for candidate in (here / name, here / f"{name}.exe"):
        if candidate.exists():
            return str(candidate)
    return shutil.which(name)


DATA_DIR = Path(os.environ.get("GATE_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
DB_PATH = DATA_DIR / "gate.db"
POLICY_PATH = DATA_DIR / "policy.yaml"

# Shared secret between the Vercel proxy and this API. Empty = open (local development only).
API_KEY = os.environ.get("GATE_API_KEY", "")

# Limits that keep one scan from eating the whole machine.
MAX_DOWNLOAD_BYTES = _int("GATE_MAX_DOWNLOAD_MB", 25) * 1024 * 1024
MAX_UNPACKED_BYTES = _int("GATE_MAX_UNPACKED_MB", 80) * 1024 * 1024
MAX_FILES = _int("GATE_MAX_FILES", 3000)
MAX_QUEUE = _int("GATE_MAX_QUEUE", 10)
ENGINE_TIMEOUT_SECONDS = _int("GATE_ENGINE_TIMEOUT", 240)

# Auto power-off: after this many idle minutes the API runs SHUTDOWN_COMMAND. 0 = never.
IDLE_SHUTDOWN_MINUTES = _int("GATE_IDLE_SHUTDOWN_MINUTES", 0)
SHUTDOWN_COMMAND = os.environ.get("GATE_SHUTDOWN_COMMAND", "sudo shutdown -h now")

SKILLSPECTOR_BIN = os.environ.get("SKILLSPECTOR_BIN") or _find_tool("skillspector")
MCP_SCANNER_BIN = os.environ.get("MCP_SCANNER_BIN") or _find_tool("mcp-scanner")
