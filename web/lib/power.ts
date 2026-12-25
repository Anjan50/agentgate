// Where the backend lives, and the on/off switch for it.
//   local mode:  BACKEND_URL is set. No switch; we only check whether the backend answers.
//   render mode: GATE_RENDER_SERVICE_ID is set. We suspend/resume that one Render web service.
//   aws mode:    GATE_EC2_INSTANCE_ID is set. We start/stop that one EC2 instance.
import {
  DescribeInstancesCommand,
  EC2Client,
  StartInstancesCommand,
  StopInstancesCommand,
} from "@aws-sdk/client-ec2";

export type PowerState = "running" | "stopped" | "starting" | "stopping" | "unknown";
export type PowerMode = "local" | "render" | "aws";
export type Power = { mode: PowerMode; state: PowerState; url: string | null; ready: boolean; detail?: string };

const instanceId = () => process.env.GATE_EC2_INSTANCE_ID || "";
const port = () => process.env.GATE_BACKEND_PORT || "8000";
const renderId = () => process.env.GATE_RENDER_SERVICE_ID || "";
const renderApi = () => process.env.GATE_RENDER_API_URL || "https://api.render.com/v1";

function ec2(): EC2Client {
  return new EC2Client({
    region: process.env.GATE_AWS_REGION || "us-east-1",
    credentials: {
      accessKeyId: process.env.GATE_AWS_ACCESS_KEY_ID || "",
      secretAccessKey: process.env.GATE_AWS_SECRET_ACCESS_KEY || "",
    },
  });
}

async function healthy(url: string): Promise<boolean> {
  try {
    const response = await fetch(`${url}/api/health`, { cache: "no-store", signal: AbortSignal.timeout(2500) });
    return response.ok;
  } catch {
    return false;
  }
}

let cached: { at: number; value: Power } | null = null;

export async function getPower(fresh = false): Promise<Power> {
  if (!fresh && cached && Date.now() - cached.at < 4000) return cached.value;
  const value = await readPower();
  cached = { at: Date.now(), value };
  return value;
}

async function readPower(): Promise<Power> {
  const local = process.env.BACKEND_URL;
  if (local) {
    const ready = await healthy(local);
    return { mode: "local", state: ready ? "running" : "stopped", url: local, ready };
  }
  if (renderId()) return readRender();
  if (instanceId()) return readAws();
  return { mode: "local", state: "unknown", url: null, ready: false, detail: "No backend is configured." };
}

// ---------- Render ----------

async function render(path: string, method: "GET" | "POST" = "GET"): Promise<any> {
  // The id goes into a URL, so only Render's own id shape is accepted.
  if (!/^srv-[a-z0-9]+$/.test(renderId())) throw new Error("GATE_RENDER_SERVICE_ID should look like srv-abc123.");
  const response = await fetch(`${renderApi()}/services/${renderId()}${path}`, {
    method,
    headers: { Authorization: `Bearer ${process.env.GATE_RENDER_API_KEY || ""}`, Accept: "application/json" },
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) {
    throw new Error(response.status === 401 ? "Render refused the API key." : `Render answered ${response.status}.`);
  }
  return response.json().catch(() => null);
}

// While the server answers we skip Render's API: fewer calls, and a faster status check.
let renderUrl: string | null = null;
let askRenderUntil = 0;

async function readRender(): Promise<Power> {
  if (renderUrl && Date.now() > askRenderUntil && (await healthy(renderUrl))) {
    return { mode: "render", state: "running", url: renderUrl, ready: true };
  }
  try {
    const service = await render("");
    if (service?.suspended === "suspended") {
      renderUrl = null;
      return { mode: "render", state: "stopped", url: null, ready: false };
    }
    const url = String(service?.serviceDetails?.url || "").replace(/\/+$/, "");
    // The API key travels to this address, so it must be an encrypted one (or this machine, for local testing).
    if (!url.startsWith("https://") && !/^http:\/\/(127\.0\.0\.1|localhost)[:/]/.test(url)) {
      return { mode: "render", state: "unknown", url: null, ready: false, detail: "Render gave no https address for the service." };
    }
    renderUrl = url;
    const ready = await healthy(url);
    // Not suspended but not answering: the free server is asleep or still deploying. The check above just woke it.
    return ready
      ? { mode: "render", state: "running", url, ready }
      : { mode: "render", state: "starting", url, ready, detail: "Waking up. A free server needs about a minute." };
  } catch (error) {
    return { mode: "render", state: "unknown", url: null, ready: false, detail: (error as Error).message };
  }
}

// ---------- AWS ----------

async function readAws(): Promise<Power> {
  try {
    const result = await ec2().send(new DescribeInstancesCommand({ InstanceIds: [instanceId()] }));
    const instance = result.Reservations?.[0]?.Instances?.[0];
    const name = instance?.State?.Name;
    const state: PowerState =
      name === "running" ? "running"
      : name === "pending" ? "starting"
      : name === "stopping" || name === "shutting-down" ? "stopping"
      : name === "stopped" ? "stopped"
      : "unknown";
    // The public IP changes on every start, so we read it each time instead of paying for a fixed one.
    const url = state === "running" && instance?.PublicIpAddress ? `http://${instance.PublicIpAddress}:${port()}` : null;
    const ready = url ? await healthy(url) : false;
    // "running" in EC2 only means the machine is on. The API needs a little longer to boot.
    return { mode: "aws", state: state === "running" && !ready ? "starting" : state, url, ready };
  } catch (error) {
    return { mode: "aws", state: "unknown", url: null, ready: false, detail: (error as Error).name };
  }
}

export async function setPower(action: "start" | "stop"): Promise<void> {
  if (process.env.BACKEND_URL || (!renderId() && !instanceId())) {
    throw new Error("Power control needs the Render or AWS settings.");
  }
  if (renderId()) {
    await render(action === "start" ? "/resume" : "/suspend", "POST");
    // A server that was just told to stop can still answer for a few seconds. Trust Render, not the server, for a minute.
    askRenderUntil = Date.now() + 60_000;
  } else {
    const input = { InstanceIds: [instanceId()] };
    await ec2().send(action === "start" ? new StartInstancesCommand(input) : new StopInstancesCommand(input));
  }
  cached = null;
}
