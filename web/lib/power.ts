// Where the backend lives, and the on/off switch for it.
//   local mode: BACKEND_URL is set. No switch; we only check whether the backend answers.
//   aws mode:   GATE_EC2_INSTANCE_ID is set. We start/stop that one EC2 instance.
import {
  DescribeInstancesCommand,
  EC2Client,
  StartInstancesCommand,
  StopInstancesCommand,
} from "@aws-sdk/client-ec2";

export type PowerState = "running" | "stopped" | "starting" | "stopping" | "unknown";
export type Power = { mode: "local" | "aws"; state: PowerState; url: string | null; ready: boolean; detail?: string };

const instanceId = () => process.env.GATE_EC2_INSTANCE_ID || "";
const port = () => process.env.GATE_BACKEND_PORT || "8000";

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
  if (!instanceId()) {
    return { mode: "local", state: "unknown", url: null, ready: false, detail: "No backend is configured." };
  }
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
  if (!instanceId()) throw new Error("Power control only works in AWS mode.");
  const input = { InstanceIds: [instanceId()] };
  await ec2().send(action === "start" ? new StartInstancesCommand(input) : new StopInstancesCommand(input));
  cached = null;
}
