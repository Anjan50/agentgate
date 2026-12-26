"use client";
import Link from "next/link";
import { use, useEffect, useMemo, useState } from "react";
import { Copy } from "@/components/Copy";
import RULES from "@/lib/rules.json";
import { CATEGORY_NAMES, call, duration, grade, SEVERITIES, type Finding, type Scan } from "@/lib/api";

const STAMP = { pass: "PASS", warn: "WARN", fail: "FAIL" } as const;
const RANK: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };

export default function ScanPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [scan, setScan] = useState<Scan | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const load = () =>
      call<Scan>(`/api/gate/scans/${id}`)
        .then((data) => {
          if (!alive) return;
          setScan(data);
          if (data.status === "queued" || data.status === "running") timer = setTimeout(load, 2000);
        })
        .catch((problem) => alive && setError(problem.message));
    load();
    return () => { alive = false; clearTimeout(timer); };
  }, [id]);

  if (error) {
    return (
      <>
        <h1>This report is not available</h1>
        <div className="note fail spaced" role="alert">{error}</div>
        <p className="muted">The free server forgets its reports each time it goes to sleep, so an old link can stop working. <Link href="/">Run the scan again</Link>.</p>
      </>
    );
  }
  if (!scan) return <p className="muted"><span className="spin" /> Loading the report.</p>;
  if (scan.status === "queued" || scan.status === "running") return <Progress scan={scan} />;
  if (scan.status === "error") {
    return (
      <>
        <p className="small muted"><Link href="/">Scans</Link> / {scan.id}</p>
        <h1>{scan.label}</h1>
        <div className="note fail spaced" role="alert">The scan could not run. {scan.error}</div>
        <Link className="btn" href="/">Try another scan</Link>
      </>
    );
  }
  return <Report scan={scan} />;
}

// ---------- while it runs ----------

function Progress({ scan }: { scan: Scan }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(timer);
  }, []);
  const mcp = scan.kind === "mcp_tools";
  const outside = mcp ? "mcp-scanner" : "skillspector";
  const steps = [
    { key: "queued", name: "Waiting for a free slot", hint: "Scans run one at a time." },
    { key: "fetch", name: mcp ? "Reading the tool list" : "Downloading the files", hint: mcp ? "The JSON is parsed, nothing is called." : "A zip from GitHub is unpacked into a temporary folder. Nothing is executed." },
    { key: "rules", name: "AgentGate rules", hint: `${RULES.length} patterns, including invisible characters.` },
    { key: outside, name: mcp ? "Cisco MCP Scanner" : "NVIDIA SkillSpector", hint: "The slow step. On the free server it takes one to two minutes." },
    { key: "decide", name: "Deciding", hint: "Merge, score, compare with the last scan, apply the policy." },
  ];
  const stage = scan.status === "queued" ? "queued" : scan.stage || "fetch";
  const at = Math.max(0, steps.findIndex((step) => step.key === stage));
  return (
    <>
      <p className="small muted"><Link href="/">Scans</Link> / {scan.id}</p>
      <h1>Scanning {scan.label}</h1>
      <p className="lead">Running for {duration(now - scan.created)}. This page updates by itself, and you can leave and come back.</p>
      <div className="panel" style={{ maxWidth: 640 }}>
        <ol className="steps" aria-live="polite">
          {steps.map((step, index) => (
            <li key={step.key} className={index < at ? "done" : index === at ? "now" : ""}>
              <span className="mark" aria-hidden="true">{index < at ? "✓" : ""}</span>
              <div>
                {step.name}
                {index === at && <div className="small muted" style={{ fontWeight: 400 }}>{step.hint}</div>}
              </div>
            </li>
          ))}
        </ol>
      </div>
    </>
  );
}

// ---------- the report ----------

function Report({ scan }: { scan: Scan }) {
  const [query, setQuery] = useState("");
  const [severity, setSeverity] = useState("all");
  const [category, setCategory] = useState("all");
  const [onlyNew, setOnlyNew] = useState(false);
  const [byFile, setByFile] = useState(true);
  const [openAll, setOpenAll] = useState(false);

  const verdict = scan.verdict ?? "fail";
  const decision = scan.decision!;
  const changes = scan.changes!;
  const findings = useMemo(
    () => [...(scan.findings ?? [])].sort((a, b) => RANK[a.severity] - RANK[b.severity] || a.file.localeCompare(b.file) || a.line - b.line),
    [scan.findings],
  );
  const open = findings.filter((f) => !f.suppressed);
  const reasons = [...decision.fail_reasons, ...decision.warn_reasons];
  const letter = grade(scan.score);
  const agreed = open.filter((f) => f.engines.length > 1).length;

  const shown = findings.filter((f) => {
    const text = `${f.title} ${f.file} ${f.rule_id} ${f.snippet}`.toLowerCase();
    return (severity === "all" || f.severity === severity)
      && (category === "all" || f.category === category)
      && (!onlyNew || f.status === "new")
      && (!query || text.includes(query.toLowerCase()));
  });
  const groups = useMemo(() => {
    const map = new Map<string, Finding[]>();
    for (const finding of shown) map.set(finding.file, [...(map.get(finding.file) ?? []), finding]);
    return [...map.entries()];
  }, [shown]);

  // Per category: how many open findings, and the worst severity among them.
  const categories = Object.keys(CATEGORY_NAMES).map((key) => {
    const inside = open.filter((f) => f.category === key);
    const worst = inside.reduce((best, f) => (RANK[f.severity] < RANK[best] ? f.severity : best), "info");
    return { key, count: inside.length, worst };
  }).filter((row) => row.key !== "other" || row.count > 0);
  const most = Math.max(1, ...categories.map((row) => row.count));

  const origin = typeof window === "undefined" ? "" : window.location.origin;
  const link = `${origin}/scans/${scan.id}`;
  const badge = `[![AgentGate](${origin}/api/gate/badge/${scan.id}.svg)](${link})`;
  const saveJson = () => {
    const blob = new Blob([JSON.stringify(scan, null, 2)], { type: "application/json" });
    const anchor = document.createElement("a");
    anchor.href = URL.createObjectURL(blob);
    anchor.download = `agentgate-${scan.id}.json`;
    anchor.click();
    URL.revokeObjectURL(anchor.href);
  };

  return (
    <>
      <p className="small muted noprint"><Link href="/">Scans</Link> / {scan.id}</p>

      <div className="verdict">
        <div className={`barrier ${verdict}`} aria-hidden="true" />
        <div className="verdict-in">
          <div className={`stamp ${verdict}`}>{STAMP[verdict]}</div>
          <div>
            <h1>{scan.label}</h1>
            {reasons.length === 0
              ? <p className="spaced" style={{ marginBottom: 0 }}>No open findings, and every engine ran.</p>
              : <ul>{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
            {decision.baseline_applied && <p className="small muted spaced" style={{ marginBottom: 0 }}>Baseline mode: only findings that are new since the last scan were counted.</p>}
          </div>
          <div className="gradebox" title="Grade from the risk score: A is 0, B under 10, C under 30, D under 60, F is 60 or more.">
            <span className={`grade big ${letter}`}>{letter}</span>
            <span className="mono">risk {scan.score} / 100</span>
          </div>
        </div>
        <div className="meta">
          <span><b>{scan.kind === "mcp_tools" ? "MCP tool list" : "Skill files"}</b></span>
          <span><b>{scan.scanned?.files ?? scan.scanned?.tools ?? 0}</b> {scan.scanned?.tools ? "tools read" : "files read"}</span>
          <span><b>{open.length}</b> open {open.length === 1 ? "finding" : "findings"}</span>
          {(scan.suppressed_count ?? 0) > 0 && <span><b>{scan.suppressed_count}</b> ignored by policy</span>}
          {scan.finished && <span>took <b>{duration(scan.finished - scan.created)}</b></span>}
          <span>{new Date(scan.created * 1000).toLocaleString()}</span>
        </div>
      </div>

      {(scan.policy_notes ?? []).length > 0 && (
        <div className="note warn">{(scan.policy_notes ?? []).map((note) => <div key={note}>{note}</div>)}</div>
      )}

      {changes.has_previous && (
        <div className={`note ${changes.new > 0 ? "warn" : "ok"}`}>
          <b>Since the previous scan:</b> {changes.fixed.length} fixed, {changes.new} new, {changes.unchanged} unchanged.{" "}
          <Link href={`/scans/${changes.previous_id}`}>Before: {changes.previous_verdict} at risk {changes.previous_score}</Link>
          {changes.fixed.length > 0 && (
            <details className="small spaced">
              <summary style={{ cursor: "pointer" }}>Show what was fixed</summary>
              <ul style={{ margin: "6px 0 0" }}>{changes.fixed.map((item, index) => <li key={index}>{item.title} <span className="muted">({item.file})</span></li>)}</ul>
            </details>
          )}
        </div>
      )}

      <div className="cols even">
        <div className="panel">
          <h2>By type of risk</h2>
          {categories.map((row) => (
            <div key={row.key} className={`catrow ${row.count ? "" : "zero"}`}>
              {row.count
                ? <button type="button" className="linkbtn" style={{ textAlign: "left" }} onClick={() => { setCategory(row.key); document.getElementById("findings")?.scrollIntoView(); }}>{CATEGORY_NAMES[row.key]}</button>
                : <span>{CATEGORY_NAMES[row.key]}</span>}
              <span className="catbar" aria-hidden="true"><i className={row.worst} style={{ width: `${(row.count / most) * 100}%` }} /></span>
              <span className="n">{row.count}</span>
            </div>
          ))}
        </div>

        <div className="panel">
          <h2>Engines</h2>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Engine</th><th>Status</th><th>Found</th><th>Time</th></tr></thead>
              <tbody>
                {(scan.engines ?? []).map((engine) => (
                  <tr key={engine.name}>
                    <td>{engine.name} <span className="muted small">{engine.version}</span></td>
                    <td>
                      <span className={`tag ${engine.status === "ok" ? "pass" : "warn"}`}>{engine.status === "ok" ? "ran" : engine.status}</span>
                      {engine.detail && <div className="small muted">{engine.detail}</div>}
                    </td>
                    <td className="mono">{engine.findings}</td>
                    <td className="mono">{duration(engine.seconds)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small muted spaced" style={{ marginBottom: 0 }}>
            {open.length === 0 ? "No engine reported an open finding."
              : `${agreed} of ${open.length} open ${open.length === 1 ? "finding was" : "findings were"} reported by more than one engine. Agreement between engines makes a finding more likely to be real.`}
          </p>
        </div>
      </div>

      <div className="panel" id="findings">
        <h2>Findings <span className="muted" style={{ fontWeight: 600 }}>{shown.length === findings.length ? findings.length : `${shown.length} of ${findings.length}`}</span></h2>
        {findings.length === 0 ? <p className="muted" style={{ marginBottom: 0 }}>Nothing was found. That means no rule matched, not that the code is proven safe.</p> : (
          <>
            <div className="toolbar">
              <input type="search" aria-label="Search findings" placeholder="Search by title, file or rule" value={query} onChange={(e) => setQuery(e.target.value)} />
              <select aria-label="Filter by type of risk" value={category} onChange={(e) => setCategory(e.target.value)}>
                <option value="all">All types</option>
                {categories.filter((row) => row.count).map((row) => <option key={row.key} value={row.key}>{CATEGORY_NAMES[row.key]}</option>)}
              </select>
            </div>
            <div className="row noprint" style={{ marginBottom: 4 }}>
              <div className="chips grow" role="group" aria-label="Filter by severity">
                <button type="button" className="chip" aria-pressed={severity === "all"} onClick={() => setSeverity("all")}>All</button>
                {SEVERITIES.filter((name) => findings.some((f) => f.severity === name)).map((name) => (
                  <button key={name} type="button" className="chip" aria-pressed={severity === name} onClick={() => setSeverity(name)}>
                    {name}<b>{findings.filter((f) => f.severity === name).length}</b>
                  </button>
                ))}
                {changes.has_previous && <button type="button" className="chip" aria-pressed={onlyNew} onClick={() => setOnlyNew(!onlyNew)}>New only</button>}
              </div>
              <button type="button" className="linkbtn small" onClick={() => setByFile(!byFile)}>{byFile ? "Show as one list" : "Group by file"}</button>
              <button type="button" className="linkbtn small" onClick={() => setOpenAll(!openAll)}>{openAll ? "Close all" : "Open all"}</button>
            </div>
            {shown.length === 0 && <p className="muted spaced">No finding matches these filters. <button type="button" className="linkbtn" onClick={() => { setQuery(""); setSeverity("all"); setCategory("all"); setOnlyNew(false); }}>Clear filters</button></p>}
            {byFile
              ? groups.map(([file, items]) => (
                <div key={file}>
                  <div className="filehead"><span>{file}</span><span>{items.length}</span></div>
                  {items.map((finding) => <FindingRow key={finding.fingerprint + finding.line + finding.rule_id} finding={finding} hasPrevious={changes.has_previous} open={openAll} showFile={false} />)}
                </div>
              ))
              : shown.map((finding) => <FindingRow key={finding.fingerprint + finding.line + finding.rule_id} finding={finding} hasPrevious={changes.has_previous} open={openAll} showFile />)}
          </>
        )}
      </div>

      <div className="panel noprint">
        <h2>Use this result</h2>
        <div className="row">
          <a className="btn ghost" href={`/api/gate/scans/${scan.id}/sarif`}>Download SARIF</a>
          <button type="button" className="btn ghost" onClick={saveJson}>Download JSON</button>
          <button type="button" className="btn ghost" onClick={() => window.print()}>Print or save as PDF</button>
          <Copy text={link} label="Copy link to this report" className="btn ghost" />
        </div>
        <p className="small muted spaced">SARIF opens in GitHub code scanning and in most editors. To fail a pull request on this verdict, see <Link href="/how#ci">use it in CI</Link>.</p>
        <label htmlFor="badge">Badge for a README. It shows the result while the scanner is on.</label>
        <div className="copyline"><pre id="badge">{badge}</pre><Copy text={badge} /></div>
      </div>
    </>
  );
}

function FindingRow({ finding, hasPrevious, open, showFile }: { finding: Finding; hasPrevious: boolean; open: boolean; showFile: boolean }) {
  const ignoreRule = `  - fingerprint: "${finding.fingerprint}"\n    reason: "why this is acceptable"\n    expires: 2027-06-30`;
  const where = finding.line ? `line ${finding.line}` : "";
  return (
    <details className={`finding ${finding.suppressed ? "suppressed" : ""}`} open={open}>
      <summary>
        <span className={`tag ${finding.severity}`}>{finding.severity}</span>
        <span className="title">{finding.title}</span>
        {hasPrevious && finding.status === "new" && <span className="tag plain">new</span>}
        {finding.engines.length > 1 && <span className="tag plain" title={`Found by ${finding.engines.join(" and ")}`}>{finding.engines.length} engines</span>}
        <span className="mono small muted where">{showFile ? `${finding.file}${finding.line ? `:${finding.line}` : ""}` : where}</span>
      </summary>
      <div className="body">
        {finding.suppressed && <p className="small"><b>Ignored by policy:</b> {finding.suppress_reason}</p>}
        <p className="small muted">{CATEGORY_NAMES[finding.category] ?? finding.category}, rule <code>{finding.rule_id}</code>, found by {finding.engines.join(" and ")}</p>
        {finding.snippet && <pre>{finding.snippet}</pre>}
        {finding.explanation && <p><b>Why it matters.</b> {finding.explanation}</p>}
        {finding.remediation && <p><b>How to fix.</b> {finding.remediation}</p>}
        <details className="small spaced">
          <summary style={{ cursor: "pointer" }} className="muted">Accept this risk instead</summary>
          <p className="muted">An admin adds this under <code>ignore:</code> in the policy. A reason is required, and the rule can expire.</p>
          <div className="copyline"><pre>{ignoreRule}</pre><Copy text={ignoreRule} /></div>
        </details>
      </div>
    </details>
  );
}
