# AgentGate

A security gate for AI agent skills and MCP servers. Give it a GitHub link, a zip, or an MCP tool list.
It reads the files (never runs them), checks them with three scan engines, applies your policy, and answers
**PASS**, **WARN** or **FAIL** with the reason and the fix for every finding.

- New here? Read **[docs/GUIDE.md](docs/GUIDE.md)**: what it is, how to use it, how it works, and the tradeoffs.
- Live site: https://agentgate-nine-gamma.vercel.app (its **How it works** page explains the checks, the verdict and the architecture).
- Going live? Read **[infra/RENDER.md](infra/RENDER.md)** (free: Vercel + Render) or **[infra/DEPLOY.md](infra/DEPLOY.md)** (AWS).

## Run it locally

Two terminals, from the project root.

```bash
# 1. Backend (Python 3.12 or 3.13)
python -m venv .venv
.venv/Scripts/pip install -r backend/requirements-dev.txt     # macOS/Linux: .venv/bin/pip
.venv/Scripts/python -m uvicorn app.main:app --app-dir backend --port 8000

# 2. Web app (Node 22+)
cd web
cp .env.example .env.local      # then fill in ADMIN_PASSWORD, SESSION_SECRET, GATE_API_KEY
npm install
npm run dev                     # http://localhost:3000
```

`GATE_API_KEY` must be the same in `web/.env.local` and `backend/.env`.

## Test

```bash
cd backend && ../.venv/Scripts/python -m pytest tests -q    # 33 tests, runs the real scanners on samples/
cd web && npm run typecheck && npm run build
```

## Layout

```
backend/app/
  fetch.py            safe download and unzip of untrusted code
  engines/native.py   AgentGate's own rules
  engines/external.py adapters for SkillSpector and Cisco MCP Scanner
  gate.py             merge, score, compare, policy decision, SARIF, badge
  pipeline.py         the scan steps, the worker queue, the idle power-off timer
  store.py            SQLite storage
  main.py             HTTP API
web/
  app/                pages (scan, report, how it works, admin) and server routes (login, power, proxy)
  lib/                session cookie, power switch (Render or EC2)
samples/              one safe skill, one risky skill, one poisoned MCP tool list
infra/                deploy guides (Render, AWS), EC2 setup script, IAM policy
```
