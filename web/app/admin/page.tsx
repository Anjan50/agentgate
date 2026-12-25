"use client";
import { useEffect, useState } from "react";
import { usePower } from "@/components/PowerPill";
import { call } from "@/lib/api";

export default function Admin() {
  const [admin, setAdmin] = useState<boolean | null>(null);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => { call<{ admin: boolean }>("/api/login").then((d) => setAdmin(d.admin)).catch(() => setAdmin(false)); }, []);

  async function login(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await call("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password }) });
      setAdmin(true);
      setPassword("");
    } catch (problem) {
      setError((problem as Error).message);
    }
    setBusy(false);
  }

  if (admin === null) return <p className="muted">Loading.</p>;
  if (!admin) {
    return (
      <>
        <h1>Admin</h1>
        <p className="lead">Sign in to switch the scanner on or off and to edit the policy.</p>
        <form className="panel" onSubmit={login} style={{ maxWidth: 420 }}>
          <label htmlFor="password">Admin password</label>
          <input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
          {error && <div className="note fail spaced" role="alert">{error}</div>}
          <div className="spaced"><button className="btn" disabled={busy}>{busy ? "Checking" : "Sign in"}</button></div>
        </form>
      </>
    );
  }
  return (
    <>
      <div className="row">
        <h1 className="grow">Admin</h1>
        <button className="btn ghost" onClick={() => call("/api/login", { method: "DELETE" }).then(() => setAdmin(false))}>Sign out</button>
      </div>
      <PowerPanel />
      <PolicyPanel />
    </>
  );
}

function PowerPanel() {
  const power = usePower(3000);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function switchTo(action: "start" | "stop") {
    setBusy(true);
    setError("");
    try {
      await call("/api/power", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action }) });
    } catch (problem) {
      setError((problem as Error).message);
    }
    setBusy(false);
  }

  const state = power?.state ?? "unknown";
  const health = power?.health;
  const moving = state === "starting" || state === "stopping";
  return (
    <div className="panel spaced">
      <h2>Scanner power</h2>
      <div className="row">
        <span className="pill"><span className={`dot ${state}`} />{state}</span>
        {power && power.mode !== "local" ? (
          <>
            <button className="btn" disabled={busy || moving || state === "running"} onClick={() => switchTo("start")}>Start server</button>
            <button className="btn danger" disabled={busy || moving || state !== "running"} onClick={() => switchTo("stop")}>Stop server</button>
          </>
        ) : (
          <span className="muted small">Local mode: start and stop the backend yourself in a terminal. The switch appears once the Render or AWS settings are added.</span>
        )}
      </div>
      {error && <div className="note fail spaced" role="alert">{error}</div>}
      {power?.detail && <p className="small muted">{power.detail}</p>}
      {health && (
        <p className="small muted" style={{ marginBottom: 0 }}>
          Engines: {Object.entries(health.engines).map(([name, ok]) => `${name} ${ok ? "ready" : "missing"}`).join(", ")}.{" "}
          {health.pending} scan(s) in progress.{" "}
          {health.idle_shutdown_minutes > 0
            ? `Switches itself off after ${health.idle_shutdown_minutes} idle minutes (idle for ${Math.floor(health.idle_seconds / 60)} now).`
            : power?.mode === "render"
              ? "Render puts the server to sleep after 15 idle minutes, and the next visit wakes it. Stop server keeps it off."
              : "Auto switch-off is disabled."}
        </p>
      )}
    </div>
  );
}

function PolicyPanel() {
  const power = usePower();
  const ready = !!power?.ready;
  const [text, setText] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (ready) call<{ text: string }>("/api/gate/policy").then((d) => setText(d.text)).catch(() => {});
  }, [ready]);

  async function save() {
    setBusy(true);
    setMessage(null);
    try {
      await call("/api/gate/policy", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
      setMessage({ ok: true, text: "Saved. The next scan uses this policy." });
    } catch (problem) {
      setMessage({ ok: false, text: (problem as Error).message });
    }
    setBusy(false);
  }

  return (
    <div className="panel">
      <h2>Policy</h2>
      <p className="small muted">The policy decides what counts as pass, warn or fail. It is checked before saving.</p>
      {!ready ? <p className="muted">Start the scanner to edit the policy.</p> : (
        <>
          <textarea aria-label="Policy YAML" value={text} onChange={(e) => setText(e.target.value)} style={{ minHeight: 380 }} spellCheck={false} />
          {message && <div className={`note spaced ${message.ok ? "" : "fail"}`} role="status">{message.text}</div>}
          <div className="spaced"><button className="btn" disabled={busy} onClick={save}>{busy ? "Saving" : "Save policy"}</button></div>
        </>
      )}
    </div>
  );
}
