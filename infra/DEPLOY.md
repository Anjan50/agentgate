# Deploying AgentGate on AWS

> No AWS credit? **[RENDER.md](RENDER.md)** is the free route: the same app with the server on Render instead of EC2.

Status: the app is tested locally. **These AWS and Vercel steps have not been run yet.** Follow them once, and fix this file where reality differs.

```
Browser ──HTTPS──> Vercel (Next.js: pages + /api routes) ──HTTP + API key──> EC2 (FastAPI + scanners)
                          │
                          └── AWS API: start / stop / describe that one EC2 instance
```

## 0. Before you create anything

1. Open the AWS Billing console and confirm your credit is **active and applying**. EC2 is not free without it.
2. Set a budget alert (for example 5 USD) so a surprise is an email, not a bill.

## 1. Push the code to GitHub

The EC2 setup script clones your repository, so it has to be on GitHub first.

## 2. Create the server (EC2)

| Setting | Value | Why |
|---|---|---|
| Image | Ubuntu 24.04 | Ships Python 3.12, which both scanners support |
| Type | t3.small (2 GB RAM) | SkillSpector used about 210 MB in testing; this leaves headroom |
| Disk | 20 GB gp3 | You pay for the disk even when the server is off |
| Security group | Inbound TCP 8000 from anywhere, **no** SSH | Vercel has no fixed IPs, so the API key is the lock |
| Metadata | IMDSv2 **required**, hop limit 1 | Stops a scanner bug from being used to read instance credentials |
| IAM role | none | The server never needs AWS permissions |
| Shutdown behaviour | **Stop** | So the idle timer's `shutdown` stops the instance instead of deleting it |
| User data | `infra/ec2-user-data.sh` with the two values filled in | Installs and starts the API on first boot |

Do **not** attach an Elastic IP. It bills while the server is off, and the web app reads the current address on every start.

## 3. Create the power-switch key (IAM)

1. Create an IAM user named `agentgate-power` with **no console access**.
2. Attach `infra/iam-policy.json` as an inline policy, after replacing REGION, ACCOUNT_ID and INSTANCE_ID.
3. Create an access key for it. This key can start and stop one instance and nothing else.

## 4. Deploy the web app (Vercel)

1. Import the repository in Vercel and set **Root Directory** to `web`.
2. Add the environment variables from `web/.env.example`:
   `ADMIN_PASSWORD`, `SESSION_SECRET`, `GATE_API_KEY`, `GATE_EC2_INSTANCE_ID`, `GATE_AWS_REGION`,
   `GATE_AWS_ACCESS_KEY_ID`, `GATE_AWS_SECRET_ACCESS_KEY`. Leave `BACKEND_URL` **unset**.
3. Deploy, open `/admin`, sign in, press **Start server**, wait about a minute for "Scanner on".

## 5. Check it

- Home page pill says "Scanner on"; run the "poisoned sample" under MCP tools JSON and expect FAIL.
- Leave it idle for 20 minutes: the pill should change to "Scanner off" on its own.
- From your laptop: `curl http://SERVER_IP:8000/api/scans` must answer 401.

## Known gaps to close before real users

- **Vercel to EC2 is plain HTTP.** The API key and the scan content cross the internet unencrypted on that hop.
  Fix: put a domain on the server and add Caddy for automatic HTTPS, then point the web app at `https://`.
- **Anyone can run scans while the server is on.** The queue is capped at 10, but there is no per-user limit.
  Fix: require sign-in to scan, or add Vercel BotID or a rate limit on `/api/gate/scans`.
- **SQLite lives on the instance disk.** It survives stop/start, but not instance deletion. Fix: snapshot the volume, or move to a managed database.
