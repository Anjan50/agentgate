// Small browser-side helpers shared by the pages.
export type PowerInfo = {
  mode: "local" | "render" | "aws";
  state: "running" | "stopped" | "starting" | "stopping" | "unknown";
  ready: boolean;
  detail?: string;
  health?: { engines: Record<string, boolean>; pending: number; idle_seconds: number; idle_shutdown_minutes: number } | null;
};

export type Finding = {
  engine: string; engines: string[]; rule_id: string; title: string; severity: string; category: string;
  file: string; line: number; snippet: string; explanation: string; remediation: string;
  fingerprint: string; suppressed: boolean; suppress_reason: string; status: string;
};

export type Scan = {
  id: string; kind: string; label: string; status: "queued" | "running" | "done" | "error";
  stage?: string;
  created: number; finished: number | null; verdict: "pass" | "warn" | "fail" | null; score: number | null; error: string | null;
  counts?: Record<string, number> | null;
  findings?: Finding[];
  engines?: { name: string; status: string; version: string; seconds: number; findings: number; detail: string }[];
  suppressed_count?: number;
  changes?: { has_previous: boolean; previous_id?: string; previous_verdict?: string; previous_score?: number; new: number; unchanged: number;
              fixed: { title: string; file: string; severity: string; rule_id: string }[] };
  decision?: { verdict: string; fail_reasons: string[]; warn_reasons: string[]; baseline_applied: boolean };
  policy_notes?: string[];
  scanned?: Record<string, number>;
};

export async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: "no-store", ...init });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
  return data as T;
}

export const CATEGORY_NAMES: Record<string, string> = {
  prompt_injection: "Prompt injection", data_exfiltration: "Data exfiltration", secrets: "Secrets and credentials",
  remote_code: "Remote code execution", destructive: "Destructive action", excess_permissions: "Excessive permissions",
  hidden_content: "Hidden content", supply_chain: "Supply chain", other: "Other",
};

export function ago(seconds: number): string {
  const diff = Math.max(0, Date.now() / 1000 - seconds);
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return new Date(seconds * 1000).toLocaleDateString();
}

export const SEVERITIES = ["critical", "high", "medium", "low"] as const;

// One letter for the whole scan, from the risk score. The verdict still comes from the policy.
export function grade(score: number | null | undefined): "A" | "B" | "C" | "D" | "F" | "?" {
  if (score === null || score === undefined) return "?";
  if (score === 0) return "A";
  if (score < 10) return "B";
  if (score < 30) return "C";
  if (score < 60) return "D";
  return "F";
}

export function duration(seconds: number): string {
  const whole = Math.max(0, Math.round(seconds));
  return whole < 60 ? `${whole} s` : `${Math.floor(whole / 60)} min ${whole % 60} s`;
}

export const CATEGORY_HELP: Record<string, string> = {
  prompt_injection: "Text that tells the model to ignore its rules or keep secrets from you.",
  data_exfiltration: "Commands that send your files to another server.",
  secrets: "Reading key files, or keys written into the code.",
  remote_code: "Downloading a script and running it in one step.",
  destructive: "Commands that delete or overwrite data.",
  excess_permissions: "Unlimited shell access, or switching off safety prompts.",
  hidden_content: "Invisible characters a person cannot see but a model reads.",
  supply_chain: "Unpinned packages and plain-HTTP MCP servers.",
};

