# Free hosting: Vercel + Render

The scan API runs as one Docker container on Render's free plan. The web app on Vercel switches it on and off.

```
Browser ──HTTPS──> Vercel (pages + /api routes) ──HTTPS + API key──> Render (FastAPI + scanners in Docker)
                          │
                          └── Render API: read state / suspend / resume that one service
```

Status: the container and the power switch were tested on a PC, with the container held to Render's free limits
and a stand-in for Render's API. **The steps below have not been run on a real Render account yet.**
Fix this file where reality differs.

## What the free plan gives you

| | Free plan | What it means here |
|---|---|---|
| CPU and memory | 0.1 CPU, 512 MB | Scans work but are slow. Measured under these limits: MCP sample 81 s, one skill folder 122 s, peak memory about 325 MB |
| Idle | Sleeps after 15 minutes without traffic | The next visit wakes it in about a minute. The status pill shows "Scanner starting" |
| Disk | Wiped on every sleep, restart and deploy | **Scan history and the saved policy reset** each time |
| Hours | 750 a month | Enough for one service running all month |

Scan one skill folder, not a whole repository: an engine is stopped after 240 seconds.

## 1. Create the service

1. Sign up at render.com and connect your GitHub account.
2. **New > Blueprint**, pick this repository. Render reads `render.yaml` and proposes one service, `agentgate-api`, on the Free plan.
3. Render asks for `GATE_API_KEY`. Paste the same value the web app uses (on Vercel, or `GATE_API_KEY` in `web/.env.production.local`).
4. Apply, and wait for the first deploy. The build takes a few minutes.
5. Open `https://YOUR-SERVICE.onrender.com/api/health`. It should answer `"ok": true` with all three engines `true`.

## 2. Create the power-switch key

1. In Render: **Account Settings > API Keys > Create API Key**.
2. Copy the service id from the service's page. It looks like `srv-abc123` and is also in the page address.

A Render API key can manage everything in your workspace, not only this service.
Keep this workspace for AgentGate alone, and delete the key in Render if it ever leaks.

## 3. Tell the web app

In Vercel, **Project Settings > Environment Variables**, add for Production:

- `GATE_RENDER_SERVICE_ID` = the `srv-...` id
- `GATE_RENDER_API_KEY` = the API key (mark it Sensitive)

Leave `BACKEND_URL` unset. Redeploy the web app so it picks them up.

## 4. Check it

- The home page pill says "Scanner on" (or "Scanner starting" for a minute if the server was asleep).
- Under **MCP tools JSON**, load the poisoned sample and scan. Expect FAIL.
- `/admin` > **Stop server**: the pill turns to "Scanner off" and scans are refused. **Start server** brings it back.
- `curl https://YOUR-SERVICE.onrender.com/api/scans` must answer 401.

## How the switch works

- **Stop** calls Render's `suspend`. A suspended service is fully off: no visitor can wake it.
- **Start** calls `resume`. Render starts the container again, which takes about a minute.
- **Asleep** is different from stopped. Render puts an idle free service to sleep by itself, and any request wakes it.
  The web app's status check counts as a request, so opening the site wakes the server.

## Known gaps

- **History is not kept.** Fix: store scans in a free Postgres database instead of SQLite on the container's disk.
- **Anyone can run scans while the server is on.** The queue is capped at 10. Fix: require sign-in to scan, or add a rate limit on `/api/gate/scans`.
- **The Render API key is wider than it needs to be.** See step 2.
