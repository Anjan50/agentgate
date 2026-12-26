"""The HTTP API. Small on purpose: it validates input, queues work, and serves results."""
import hmac
import re
import tempfile
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from . import config, fetch, gate, pipeline, store
from .engines import native


@asynccontextmanager
async def lifespan(_: FastAPI):
    pipeline.start_background()
    yield


app = FastAPI(title="AgentGate API", version="1.0", lifespan=lifespan, docs_url=None, redoc_url=None)


def require_key(x_gate_key: str = Header(default="")) -> None:
    """Only the web app's server side knows this key, so browsers cannot call the API directly."""
    if config.API_KEY and not hmac.compare_digest(x_gate_key.encode(), config.API_KEY.encode()):
        raise HTTPException(status_code=401, detail="Missing or wrong API key.")


def require_admin(x_gate_admin: str = Header(default="")) -> None:
    """The web app sets this header only after the admin password was checked."""
    if x_gate_admin != "1":
        raise HTTPException(status_code=403, detail="Admin sign-in required.")


@app.exception_handler(fetch.FetchError)
async def fetch_error(_: Request, error: fetch.FetchError):
    return JSONResponse(status_code=400, content={"detail": str(error)})


class ScanRequest(BaseModel):
    kind: str = Field(pattern="^(repo|mcp_tools)$")
    url: str = Field(default="", max_length=600)
    tools_json: str = Field(default="", max_length=2_000_000)
    label: str = Field(default="", max_length=80)


@app.get("/api/health")
def health():
    # Deliberately does not call pipeline.touch(): status polling must not keep the server awake.
    return {
        "ok": True,
        "engines": {
            "agentgate": True,
            "skillspector": bool(config.SKILLSPECTOR_BIN),
            "mcp-scanner": bool(config.MCP_SCANNER_BIN),
        },
        "pending": store.pending_count(),
        "idle_seconds": int(pipeline.idle_seconds()),
        "idle_shutdown_minutes": config.IDLE_SHUTDOWN_MINUTES,
    }


@app.get("/api/rules", dependencies=[Depends(require_key)])
def list_rules():
    return {"engine": native.ENGINE, "version": native.VERSION, "rules": native.catalogue()}


@app.post("/api/scans", dependencies=[Depends(require_key)])
def create_scan(body: ScanRequest):
    if body.kind == "repo":
        target = fetch.parse_github_url(body.url)
        scan_id = pipeline.submit("repo", target.key, target.label, {"url": body.url})
    else:
        tools = pipeline.parse_tools(body.tools_json)
        label = re.sub(r"[^\w .\-/]", "", body.label).strip() or f"MCP tools ({len(tools)})"
        key = f"mcp:{label.lower()}" if body.label.strip() else pipeline.tools_key(body.tools_json)
        scan_id = pipeline.submit("mcp_tools", key, label, {"tools_json": body.tools_json})
    return {"id": scan_id}


@app.post("/api/scans/upload", dependencies=[Depends(require_key)])
async def upload_scan(file: UploadFile):
    name = re.sub(r"[^\w.\-]", "_", file.filename or "upload.zip")[:80]
    if not name.lower().endswith(".zip"):
        raise fetch.FetchError("Upload a .zip file of the skill folder.")
    data = await file.read(config.MAX_DOWNLOAD_BYTES + 1)
    if len(data) > config.MAX_DOWNLOAD_BYTES:
        raise fetch.FetchError(f"Zip is larger than {config.MAX_DOWNLOAD_BYTES // 1048576} MB.")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".zip", prefix="gate-up-") as handle:
        handle.write(data)
    scan_id = pipeline.submit("repo", f"zip:{name.lower()}", f"upload: {name}", {"zip_path": handle.name})
    return {"id": scan_id}


@app.get("/api/scans", dependencies=[Depends(require_key)])
def list_scans():
    return {"scans": store.recent()}


def _scan_or_404(scan_id: str) -> dict:
    scan = store.get(scan_id) if re.fullmatch(r"[0-9a-f]{12}", scan_id) else None
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found.")
    return scan


@app.get("/api/scans/{scan_id}", dependencies=[Depends(require_key)])
def get_scan(scan_id: str):
    scan = _scan_or_404(scan_id)
    if scan["status"] in ("queued", "running"):
        pipeline.touch()
        scan["stage"] = pipeline.stage_of(scan_id)
    return scan


@app.get("/api/scans/{scan_id}/sarif", dependencies=[Depends(require_key)])
def get_sarif(scan_id: str):
    scan = _scan_or_404(scan_id)
    if scan["status"] != "done":
        raise HTTPException(status_code=409, detail="Scan has not finished.")
    return JSONResponse(gate.to_sarif(scan), headers={"Content-Disposition": f'attachment; filename="agentgate-{scan_id}.sarif"'})


@app.get("/api/badge/{scan_id}.svg", dependencies=[Depends(require_key)])
def badge(scan_id: str):
    scan = store.get(scan_id) if re.fullmatch(r"[0-9a-f]{12}", scan_id) else None
    return Response(gate.badge_svg(scan and scan.get("verdict")), media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=300"})


class PolicyBody(BaseModel):
    text: str = Field(max_length=20_000)


@app.get("/api/policy", dependencies=[Depends(require_key)])
def get_policy():
    return {"text": gate.load_policy_text()}


@app.put("/api/policy", dependencies=[Depends(require_key), Depends(require_admin)])
def put_policy(body: PolicyBody):
    try:
        gate.parse_policy(body.text)
    except gate.PolicyError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.POLICY_PATH.write_text(body.text, encoding="utf-8")
    pipeline.touch()
    return {"ok": True}
