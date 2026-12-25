"use client";
import Link from "next/link";
import { use, useEffect, useState } from "react";
import { CATEGORY_NAMES, call, type Finding, type Scan } from "@/lib/api";

const VERDICT_WORD = { pass: "PASS", warn: "WARN", fail: "FAIL" } as const;
const ORDER = ["critical", "high", "medium", "low", "info"];

export default function ScanPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [scan, setScan] = useState<Scan | null>(null);
  const [error, setError] = useState("");
  const [severity, setSeverity] = useState("all");
  const [onlyNew, setOnlyNew] = useState(false);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const load = () =>
      call<Scan>(`/api/gate/scans/${id}`)
        .then((data) => {
          if (!alive) return;
          setScan(data);
          if (data.status === "queued" || data.status === "running") timer = setTimeout(load, 1500);
        })
        .catch((problem) => alive && setError(problem.message));
    load();
    return () => { alive = false; clearTimeout(timer); };
  }, [id]);

  if (error) return <div className="note fail" role="alert">{error} <Link href="/">Back to scans</Link></div>;
  if (!scan) return <p className="muted">Loading.</p>;

  if (scan.status === "queued" || scan.status === "running") {
    return (
      <>
        <h1>{scan.label}</h1>
        <div className="panel"><span className="spin" /> {scan.status === "queued" ? "Waiting in the queue." : "Scanning. Most scans finish in under 20 seconds."}</div>
      </>
    );
  }
  if (scan.status === "error") {
    return (
      <>
        <h1>{scan.label}</h1>
        <div className="note fail" role="alert">The scan could not run: {scan.error}</div>
        <Link href="/">Try another scan</Link>
      </>
    );
  }

  const verdict = scan.verdict ?? "fail";
  const decision = scan.decision!;
  const changes = scan.changes!;
  const findings = scan.findings ?? [];
  const shown = findings.filter((f) => (severity === "all" || f.severity === severity) && (!onlyNew || f.status === "new"));
  const reasons = [...decision.fail_reasons, ...decision.warn_reasons];
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  const badge = `[![AgentGate](${origin}/api/gate/badge/${scan.id}.svg)](${origin}/scans/${scan.id})`;

  return (
    <>
      <p className="small muted"><Link href="/">Scans</Link> / {scan.id}</p>
      <h1>{scan.label}</h1>

      <div className={`verdict ${verdict}`}>
        <div className="word">{VERDICT_WORD[verdict]}</div>
        <div>
          {reasons.length === 0 ? <div>No open findings. Every engine ran.</div> : <ul>{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
          {decision.baseline_applied && <div className="small muted">Baseline mode: only findings that are new since the last scan were counted.</div>}
        </div>
        <div className="score"><b>{scan.score}</b><span className="small muted">risk / 100</span></div>
      </div>

      <div className="panel">
        <h2>Summary</h2>
        <div className="stats">
          {["critical", "high", "medium", "low"].map((name) => (
            <div className="stat" key={name}><b>{scan.counts?.[name] ?? 0}</b><span className="small muted">{name}</span></div>
          ))}
          <div className="stat"><b>{scan.suppressed_count ?? 0}</b><span className="small muted">ignored by policy</span></div>
          <div className="stat"><b>{scan.scanned?.files ?? scan.scanned?.tools ?? 0}</b><span className="small muted">{scan.scanned?.tools ? "tools read" : "files read"}</span></div>
        </div>
        {(scan.policy_notes ?? []).map((note) => <p className="small muted" key={note}>{note}</p>)}
      </div>

      {changes.has_previous && (
        <div className="panel">
          <h2>Since the previous scan</h2>
          <p>
            <b>{changes.fixed.length}</b> fixed, <b>{changes.new}</b> new, <b>{changes.unchanged}</b> unchanged.{" "}
            <span className="muted">
              Before: <Link href={`/scans/${changes.previous_id}`}>{changes.previous_verdict} at score {changes.previous_score}</Link>.
            </span>
          </p>
          {changes.fixed.length > 0 && (
            <ul className="small">{changes.fixed.map((item, index) => <li key={index}>Fixed: {item.title} <span className="muted">({item.file})</span></li>)}</ul>
          )}
        </div>
      )}

      <div className="panel">
        <h2>Engines</h2>
        <table>
          <thead><tr><th>Engine</th><th>Status</th><th>Findings</th><th>Time</th></tr></thead>
          <tbody>
            {(scan.engines ?? []).map((engine) => (
              <tr key={engine.name}>
                <td>{engine.name} <span className="muted small">{engine.version}</span></td>
                <td><span className={`tag ${engine.status === "ok" ? "pass" : "warn"}`}>{engine.status}</span> <span className="small muted">{engine.detail}</span></td>
                <td className="mono">{engine.findings}</td>
                <td className="mono">{engine.seconds}s</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <div className="row" style={{ marginBottom: 6 }}>
          <h2 className="grow" style={{ margin: 0 }}>Findings ({shown.length} of {findings.length})</h2>
          {changes.has_previous && (
            <label className="row small" style={{ margin: 0 }}>
              <input type="checkbox" checked={onlyNew} onChange={(e) => setOnlyNew(e.target.checked)} /> New only
            </label>
          )}
          <select aria-label="Filter by severity" value={severity} onChange={(e) => setSeverity(e.target.value)} style={{ width: "auto" }}>
            <option value="all">All severities</option>
            {ORDER.map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
        </div>
        {findings.length === 0 && <p className="muted">Nothing found.</p>}
        {shown.map((finding) => <FindingRow key={finding.fingerprint + finding.line} finding={finding} hasPrevious={changes.has_previous} />)}
      </div>

      <div className="panel">
        <h2>Use this result</h2>
        <div className="row">
          <a className="btn ghost" href={`/api/gate/scans/${scan.id}/sarif`}>Download SARIF</a>
          <span className="small muted">SARIF opens in GitHub code scanning and in most editors.</span>
        </div>
        <p className="small muted spaced" style={{ marginBottom: 0 }}>README badge (shows the result while the scanner is on):</p>
        <pre>{badge}</pre>
      </div>
    </>
  );
}

function FindingRow({ finding, hasPrevious }: { finding: Finding; hasPrevious: boolean }) {
  const ignoreRule = `  - fingerprint: "${finding.fingerprint}"\n    reason: "why this is acceptable"\n    expires: 2027-06-30`;
  return (
    <details className={`finding ${finding.suppressed ? "suppressed" : ""}`}>
      <summary>
        <span className={`tag ${finding.severity}`}>{finding.severity}</span>
        <span className="title">{finding.title}</span>
        {hasPrevious && finding.status === "new" && <span className="tag plain">new</span>}
        {finding.engines.length > 1 && <span className="tag plain" title="More than one engine found this">{finding.engines.length} engines</span>}
        <span className="mono small muted">{finding.file}{finding.line ? `:${finding.line}` : ""}</span>
      </summary>
      <div className="body">
        {finding.suppressed && <p className="small"><b>Ignored by policy:</b> {finding.suppress_reason}</p>}
        <p className="small muted">{CATEGORY_NAMES[finding.category]} · rule {finding.rule_id} · found by {finding.engines.join(" + ")}</p>
        {finding.snippet && <pre>{finding.snippet}</pre>}
        {finding.explanation && <p><b>Why it matters.</b> {finding.explanation}</p>}
        {finding.remediation && <p><b>How to fix.</b> {finding.remediation}</p>}
        <p className="small muted">To accept this risk, an admin adds this under <code>ignore:</code> in the policy:</p>
        <pre>{ignoreRule}</pre>
      </div>
    </details>
  );
}
