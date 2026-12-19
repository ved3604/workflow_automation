import React, { useEffect, useRef, useState } from "react";
import { apiFetch, getApiBase, getToken, loginAdmin, setToken } from "./api";

const GLOBAL_TABS = [
  { id: "sites", label: "Dashboard & Sites" },
  { id: "add_site", label: "+ Add Customer Site" },
  { id: "alerts", label: "Alerts & SMTP" },
];

const SITE_TABS = [
  { id: "runs", label: "Runs & Timeline" },
  { id: "workflows", label: "Workflows" },
  { id: "healed", label: "Healed Selectors" },
  { id: "profiles", label: "Profiles & Docs" },
  { id: "extension", label: "Browser Extension" },
  { id: "alerts", label: "Alerts & Logs" },
];

function LoginScreen({ onSuccess }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setErr("");
    setBusy(true);
    try {
      const data = await loginAdmin(email, password);
      onSuccess(data.user);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="brand-logo" style={{ width: 46, height: 46, fontSize: 20, margin: "0 auto 14px", borderRadius: 12 }}>R</div>
        <h1>ResilientAuto Control Plane</h1>
        <p>Super-Admin sign in for multi-site automation &amp; alerts</p>
        {err && <div className="error-banner">{err}</div>}
        <form onSubmit={submit}>
          <label>Admin Email</label>
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@company.io" required />
          <label>Password</label>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Enter password" required />
          <button className="btn" type="submit" disabled={busy} style={{ width: "100%", padding: 11, marginTop: 18 }}>
            {busy ? "Signing in..." : "Sign In"}
          </button>
        </form>
        <p style={{ marginTop: 18, marginBottom: 0, fontSize: 11.5, color: "#94a3b8" }}>
          Protected session &middot; X-API-Key preserved for headless runners &amp; extension
        </p>
      </div>
    </div>
  );
}

export default function App() {
  const [authed, setAuthed] = useState(Boolean(getToken()));
  const [userEmail, setUserEmail] = useState("admin@resilientauto.io");
  const [activeSite, setActiveSite] = useState(""); // "" = Global Dashboard view
  const [tab, setTab] = useState("sites");
  const [err, setErr] = useState("");
  const [notice, setNotice] = useState("");

  const [sites, setSites] = useState([]);
  const [runs, setRuns] = useState([]);
  const [selectedRunId, setSelectedRunId] = useState(null);
  const [runDetail, setRunDetail] = useState(null);
  const [workflows, setWorkflows] = useState([]);
  const [healed, setHealed] = useState([]);
  const [profiles, setProfiles] = useState([]);
  const [mappingLogs, setMappingLogs] = useState([]);
  const [alertLogs, setAlertLogs] = useState([]);
  const [smtp, setSmtp] = useState({
    enabled: false, smtp_host: "smtp.gmail.com", smtp_port: 587, smtp_username: "", smtp_password: "", use_tls: true, from_email: "", to_email: "", has_password: false,
  });

  const [manualSelector, setManualSelector] = useState("");
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadName, setUploadName] = useState("");
  const [newSite, setNewSite] = useState({ name: "", base_url: "", customer: "", environment: "production" });
  const [isRefreshing, setIsRefreshing] = useState(false);

  const hasLiveRuns = runs.some((r) => r.status === "queued" || r.status === "running");
  const liveRunRef = useRef(false);
  liveRunRef.current = hasLiveRuns;

  async function refreshAll(siteOverride) {
    if (!authed) return;
    const siteName = siteOverride !== undefined ? siteOverride : activeSite;
    setIsRefreshing(true);
    try {
      const qs = siteName ? `?site_name=${encodeURIComponent(siteName)}` : "";
      const [s, r, w, h, p, ml, al] = await Promise.all([
        apiFetch("/sites"),
        apiFetch(`/runs${qs}`),
        apiFetch(`/workflows${qs}`),
        apiFetch(`/healed-selectors${qs}`),
        apiFetch(`/profiles${qs}`),
        apiFetch("/mapping-logs"),
        apiFetch("/alerts/logs"),
      ]);
      setErr("");
      setSites(s);
      setRuns(r);
      setWorkflows(w);
      setHealed(h);
      setProfiles(p);
      setMappingLogs(ml);
      setAlertLogs(al);
      setSelectedRunId((prev) => {
        if (prev && r.some((item) => item.id === prev)) return prev;
        return r.length > 0 ? r[0].id : null;
      });
    } catch (e) {
      if (e.message === "UNAUTHORIZED") setAuthed(false);
      else setErr(e.message);
    } finally {
      setIsRefreshing(false);
    }
  }

  async function loadSmtpOnce() {
    try {
      const cfg = await apiFetch("/alerts/smtp");
      setSmtp((prev) => ({ ...prev, ...cfg, smtp_password: "" }));
    } catch (_) {}
  }

  // Fetch ONCE on login or site switch (stops spamming terminal logs when idle!)
  useEffect(() => {
    if (!authed) return;
    loadSmtpOnce();
    refreshAll(activeSite);
  }, [authed, activeSite]);

  // Smart Polling: ONLY poll every 2.5s while a workflow run is actively queued or running!
  useEffect(() => {
    if (!authed || !hasLiveRuns) return;
    const id = setInterval(() => {
      if (liveRunRef.current) refreshAll(activeSite);
    }, 2500);
    return () => clearInterval(id);
  }, [authed, hasLiveRuns, activeSite]);

  // Load selected run detail when clicked (and live-poll ONLY while that run is active)
  useEffect(() => {
    if (!authed || !selectedRunId) {
      setRunDetail(null);
      return;
    }
    let alive = true;
    const loadDetail = async () => {
      try {
        const d = await apiFetch(`/runs/${selectedRunId}`);
        if (alive) setRunDetail(d);
      } catch (_) {}
    };
    loadDetail();
    if (!hasLiveRuns) return () => { alive = false; };
    const id = setInterval(loadDetail, 2500);
    return () => { alive = false; clearInterval(id); };
  }, [authed, selectedRunId, hasLiveRuns]);

  function openSite(siteName, targetTab = "runs") {
    setActiveSite(siteName);
    setSelectedRunId(null);
    setTab(targetTab);
    setNotice("");
  }

  function backToAllSites() {
    setActiveSite("");
    setSelectedRunId(null);
    setTab("sites");
    setNotice("");
  }

  if (!authed) {
    return (
      <LoginScreen
        onSuccess={(u) => {
          setUserEmail(u?.email || "admin@resilientauto.io");
          setAuthed(true);
        }}
      />
    );
  }

  async function triggerRun(workflowId) {
    try {
      const res = await apiFetch("/runs", { method: "POST", body: JSON.stringify({ workflow_id: workflowId, trigger: "control_plane" }) });
      setSelectedRunId(res.id);
      setTab("runs");
      setNotice(`Started Run #${res.id}. Auto-polling enabled while running...`);
      refreshAll();
    } catch (e) { setErr(e.message); }
  }

  async function handleResume(runId, sel = "") {
    try {
      await apiFetch(`/runs/${runId}/resume`, { method: "POST", body: JSON.stringify({ manual_selector: sel || null }) });
      setManualSelector("");
      setNotice(`Resume signal sent to Run #${runId}.`);
      refreshAll();
    } catch (e) { setErr(e.message); }
  }

  async function handleAbort(runId) {
    try {
      await apiFetch(`/runs/${runId}/abort`, { method: "POST" });
      refreshAll();
    } catch (e) { setErr(e.message); }
  }

  async function handleUpload(e) {
    e.preventDefault();
    if (!uploadFile) return;
    try {
      const fd = new FormData();
      fd.append("file", uploadFile);
      fd.append("name", uploadName);
      fd.append("kind", "vendor");
      await apiFetch("/profiles/upload", { method: "POST", body: fd });
      setUploadFile(null);
      setUploadName("");
      setNotice("Profile document uploaded and extracted.");
      refreshAll();
    } catch (ex) { setErr(ex.message); }
  }

  async function handleAddSite(e) {
    e.preventDefault();
    try {
      await apiFetch("/sites", { method: "POST", body: JSON.stringify(newSite) });
      const createdName = newSite.name;
      setNewSite({ name: "", base_url: "", customer: "", environment: "production" });
      setNotice(`Customer site "${createdName}" registered.`);
      setTab("sites");
      refreshAll("");
    } catch (ex) { setErr(ex.message); }
  }

  async function saveSmtp(e) {
    e.preventDefault();
    try {
      await apiFetch("/alerts/smtp", { method: "PUT", body: JSON.stringify({ ...smtp, smtp_port: Number(smtp.smtp_port) }) });
      setNotice("SMTP settings saved (password encrypted with Fernet).");
      loadSmtpOnce();
    } catch (ex) { setErr(ex.message); }
  }

  async function testAlert() {
    try {
      const res = await apiFetch("/alerts/test", { method: "POST", body: JSON.stringify({ recipient: smtp.to_email || null }) });
      setNotice(`Test alert logged: status=${res.delivery_status} (${res.recipient})`);
      refreshAll();
    } catch (ex) { setErr(ex.message); }
  }

  const totalLlm = runs.reduce((a, r) => a + (r.llm_calls || 0), 0);
  const zeroLlmRuns = runs.filter((r) => r.status === "succeeded" && r.llm_calls === 0).length;
  const pausedRuns = runs.filter((r) => r.status === "paused").length;
  const totalWorkflowsAcrossSites = sites.reduce((a, s) => a + (s.workflow_count || 0), 0);
  const totalRunsAcrossSites = sites.reduce((a, s) => a + (s.run_count || 0), 0);
  const totalHealedAcrossSites = sites.reduce((a, s) => a + (s.healed_count || 0), 0);

  return (
    <div className="layout">
      <aside>
        <div className="brand-row" style={{ cursor: "pointer" }} onClick={backToAllSites}>
          <div className="brand-logo">R</div>
          <div>
            <div className="brand">ResilientAuto</div>
            <div className="brand-sub">Super-Admin Plane</div>
          </div>
        </div>

        {/* Context-Aware Sidebar: Global view vs Inside a Selected Customer Site */}
        {!activeSite ? (
          <>
            <div style={{ fontSize: 10.5, fontWeight: 700, color: "#94a3b8", textTransform: "uppercase", padding: "6px 10px 4px", letterSpacing: "0.06em" }}>
              Global Console
            </div>
            {GLOBAL_TABS.map((t) => (
              <button key={t.id} className={`nav-btn ${tab === t.id ? "active" : ""}`} onClick={() => { setTab(t.id); setNotice(""); }}>
                {t.label}
              </button>
            ))}
          </>
        ) : (
          <>
            <button className="nav-btn" onClick={backToAllSites} style={{ color: "var(--muted)", marginBottom: 6 }}>
              &larr; All Customers &amp; Sites
            </button>
            <div style={{ padding: "8px 10px", marginBottom: 8, background: "var(--accent-soft)", border: "1px solid #bfdbfe", borderRadius: 8 }}>
              <div style={{ fontSize: 10, fontWeight: 700, color: "var(--accent)", textTransform: "uppercase", letterSpacing: "0.05em" }}>Selected Site</div>
              <div style={{ fontSize: 13, fontWeight: 700, color: "var(--text)", marginTop: 2 }}>{activeSite}</div>
            </div>
            {SITE_TABS.map((t) => (
              <button key={t.id} className={`nav-btn ${tab === t.id ? "active" : ""}`} onClick={() => { setTab(t.id); setNotice(""); }}>
                {t.label}
                {t.id === "runs" && pausedRuns > 0 && <span className="badge b-paused" style={{ marginLeft: 6 }}>{pausedRuns}</span>}
              </button>
            ))}
          </>
        )}

        <div className="sidebar-footer">
          <div><strong style={{ color: "var(--text)" }}>{userEmail}</strong></div>
          <div className="mono" style={{ fontSize: 11 }}>{getApiBase()}</div>
          <button className="btn btn-secondary" onClick={() => { setToken(""); setAuthed(false); }}>Sign Out</button>
        </div>
      </aside>

      <div className="main-col">
        <div className="topbar">
          <div className="site-switcher">
            <span>Workspace:</span>
            <select
              value={activeSite}
              onChange={(e) => {
                const v = e.target.value;
                if (!v) backToAllSites();
                else openSite(v, "runs");
              }}
            >
              <option value="">All Customers &amp; Sites ({sites.length})</option>
              {sites.map((s) => (
                <option key={s.id} value={s.name}>{s.name} — {s.customer || s.environment}</option>
              ))}
            </select>
          </div>
          <div className="row">
            <button className="btn btn-secondary" onClick={() => refreshAll()} disabled={isRefreshing}>
              {isRefreshing ? "Refreshing..." : "↻ Refresh"}
            </button>
            {hasLiveRuns ? (
              <span className="badge b-running">Live Polling Active</span>
            ) : (
              <span className="badge b-active">Idle (0 Polling Spam)</span>
            )}
          </div>
        </div>

        <main>
          {err && <div className="error-banner">{err}</div>}
          {notice && <div className="ok-banner">{notice}</div>}

          {/* GLOBAL DASHBOARD: Clean Site Counts Only! */}
          {!activeSite && tab === "sites" && (
            <div>
              <h1>Customer Portals &amp; Sites</h1>
              <p className="sub">Select any customer website to open its workflows, runs, healed selectors, profiles, and extension logs.</p>

              <div className="kpi-row">
                <div className="kpi"><div className="label">Total Sites</div><div className="val">{sites.length}</div></div>
                <div className="kpi"><div className="label">Total Workflows</div><div className="val" style={{ color: "var(--accent)" }}>{totalWorkflowsAcrossSites}</div></div>
                <div className="kpi"><div className="label">Total Runs</div><div className="val" style={{ color: "var(--ok)" }}>{totalRunsAcrossSites}</div></div>
                <div className="kpi"><div className="label">Saved Healed Fixes</div><div className="val" style={{ color: "var(--heal)" }}>{totalHealedAcrossSites}</div></div>
              </div>

              <div className="grid-3">
                {sites.map((s) => (
                  <div className="site-card" key={s.id}>
                    <div className="between">
                      <span className={`badge b-${s.environment}`}>{s.environment}</span>
                      {s.paused_count > 0 && <span className="badge b-paused">{s.paused_count} paused</span>}
                    </div>
                    <div>
                      <h3 style={{ margin: 0 }}>{s.name}</h3>
                      <div style={{ color: "var(--muted)", fontSize: 12.5 }}>{s.customer || "Enterprise Customer"}</div>
                      <div className="mono" style={{ color: "var(--accent)", marginTop: 4 }}>{s.base_url}</div>
                    </div>
                    <div className="between" style={{ fontSize: 12.5, color: "var(--muted)", borderTop: "1px solid var(--border)", paddingTop: 10 }}>
                      <span><strong>{s.workflow_count}</strong> workflows</span>
                      <span><strong>{s.run_count}</strong> runs</span>
                      <span><strong>{s.healed_count}</strong> healed</span>
                    </div>
                    <button className="btn" onClick={() => openSite(s.name, "runs")} style={{ width: "100%" }}>
                      Open Workspace &rarr;
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* DEDICATED LEFT-PANEL: + Add Customer Site */}
          {!activeSite && tab === "add_site" && (
            <div>
              <h1>Add New Customer Site</h1>
              <p className="sub">Register a customer portal or target website to manage its workflows, runs, and self-healing history separately.</p>
              <div className="card" style={{ maxWidth: 680 }}>
                <form className="form-grid" onSubmit={handleAddSite}>
                  <div className="form-field"><label>Site Name</label><input type="text" placeholder="e.g. Global Supply Portal" value={newSite.name} onChange={(e) => setNewSite({ ...newSite, name: e.target.value })} required /></div>
                  <div className="form-field"><label>Customer Name</label><input type="text" placeholder="e.g. Global Logistics Ltd." value={newSite.customer} onChange={(e) => setNewSite({ ...newSite, customer: e.target.value })} /></div>
                  <div className="form-field"><label>Base URL</label><input type="text" placeholder="https://portal.customer.com" value={newSite.base_url} onChange={(e) => setNewSite({ ...newSite, base_url: e.target.value })} required /></div>
                  <div className="form-field">
                    <label>Environment</label>
                    <select value={newSite.environment} onChange={(e) => setNewSite({ ...newSite, environment: e.target.value })}>
                      <option value="production">Production</option>
                      <option value="staging">Staging</option>
                      <option value="sandbox">Sandbox</option>
                    </select>
                  </div>
                  <div className="row" style={{ marginTop: 8 }}>
                    <button className="btn" type="submit">+ Register Customer Site</button>
                    <button className="btn btn-secondary" type="button" onClick={() => setTab("sites")}>Cancel</button>
                  </div>
                </form>
              </div>
            </div>
          )}

          {/* SITE KPIs (only shown inside a selected site's feature tabs) */}
          {activeSite && tab !== "alerts" && (
            <div className="kpi-row">
              <div className="kpi"><div className="label">Site Runs</div><div className="val">{runs.length}</div></div>
              <div className="kpi"><div className="label">Zero-LLM Successes</div><div className="val" style={{ color: "var(--ok)" }}>{zeroLlmRuns}</div></div>
              <div className="kpi"><div className="label">Total LLM Calls</div><div className="val" style={{ color: "var(--accent)" }}>{totalLlm}</div></div>
              <div className="kpi"><div className="label">Saved Healed Fixes</div><div className="val" style={{ color: "var(--heal)" }}>{healed.length}</div></div>
            </div>
          )}

          {activeSite && tab === "runs" && (
            <div>
              <h1>Runs &amp; Step Timeline</h1>
              <p className="sub">Scoped to <strong>{activeSite}</strong> — click Inspect on any run to review step details, screenshots, and AI repair diffs.</p>
              <div className="card">
                <table>
                  <thead>
                    <tr><th>ID</th><th>Workflow</th><th>Status</th><th>LLM Calls</th><th>Healed</th><th>Trigger</th><th></th></tr>
                  </thead>
                  <tbody>
                    {runs.map((r) => (
                      <tr key={r.id} style={{ background: selectedRunId === r.id ? "#eff6ff" : "transparent" }}>
                        <td className="mono">#{r.id}</td>
                        <td style={{ fontWeight: 600 }}>{r.workflow_name}</td>
                        <td><span className={`badge b-${r.status}`}>{r.status}</span></td>
                        <td className="mono">{r.llm_calls}</td>
                        <td className="mono">{r.healed_count}</td>
                        <td>{r.trigger}</td>
                        <td>
                          <button className={`btn ${selectedRunId === r.id ? "" : "btn-secondary"}`} onClick={() => setSelectedRunId(r.id)}>
                            {selectedRunId === r.id ? "Viewing" : "Inspect"}
                          </button>
                        </td>
                      </tr>
                    ))}
                    {runs.length === 0 && <tr><td colSpan={7} style={{ color: "var(--muted)" }}>No runs recorded for this site yet.</td></tr>}
                  </tbody>
                </table>
              </div>

              {runDetail && (
                <div className="card">
                  <div className="between">
                    <div>
                      <h2 style={{ margin: 0 }}>Run #{runDetail.id} — {runDetail.workflow_name}</h2>
                      <div className="sub" style={{ margin: "4px 0 0" }}>
                        <span className={`badge b-${runDetail.status}`}>{runDetail.status}</span> &nbsp;&middot;&nbsp;
                        LLM Calls: <strong>{runDetail.llm_calls}</strong> &nbsp;&middot;&nbsp;
                        Healed: <strong>{runDetail.healed_count}</strong>
                      </div>
                    </div>
                  </div>

                  {runDetail.status === "paused" && (
                    <div className="pause-box">
                      <strong style={{ color: "var(--warn)" }}>Human Takeover Required — Critical Alert Logged</strong>
                      <p style={{ fontSize: 13, margin: "6px 0 10px" }}>{runDetail.error_message}</p>
                      <div className="row">
                        <button className="btn btn-ok" onClick={() => handleResume(runDetail.id)}>Resume Same Step</button>
                        <input type="text" placeholder="Manual CSS selector e.g. #v2-final-confirm-x9" value={manualSelector} onChange={(e) => setManualSelector(e.target.value)} style={{ minWidth: 260 }} />
                        <button className="btn" onClick={() => handleResume(runDetail.id, manualSelector)}>Retry w/ Selector</button>
                        <button className="btn btn-danger" onClick={() => handleAbort(runDetail.id)}>Abort</button>
                      </div>
                    </div>
                  )}

                  <div style={{ marginTop: 16 }}>
                    {runDetail.steps.map((s) => {
                      const shot = s.artifacts.find((a) => a.type === "screenshot");
                      const diff = s.artifacts.find((a) => a.type === "repair_diff");
                      const errArt = s.artifacts.find((a) => a.type === "error");
                      return (
                        <div key={s.id} className={`timeline-step s-${s.status}`}>
                          <div className="between">
                            <div>
                              <strong>{s.step_order}. {s.step_name}</strong> &nbsp;
                              <span className="badge b-info">{s.action}</span> &nbsp;
                              <span className={`badge b-${s.status}`}>{s.status}</span>
                              {s.healed && s.heal_source && <> &nbsp;<span className="badge b-healed">healed: {s.heal_source}</span></>}
                            </div>
                            <div className="mono" style={{ color: "var(--muted)" }}>attempts: {s.attempts} &middot; {s.duration_ms}ms</div>
                          </div>
                          {s.selector_used && <div className="mono" style={{ color: "var(--muted)", marginTop: 4 }}>selector: {s.selector_used}</div>}
                          {s.error && <div style={{ color: "var(--bad)", fontSize: 12.5, marginTop: 4 }}>{s.error}</div>}
                          {Object.keys(s.output || {}).length > 0 && <div className="mono" style={{ color: "var(--ok)", marginTop: 4 }}>output: {JSON.stringify(s.output)}</div>}
                          {(shot || diff || errArt) && (
                            <div className="art-grid">
                              {shot && (
                                <div>
                                  <div className="mono" style={{ color: "var(--muted)", marginBottom: 6 }}>Diagnostic Screenshot</div>
                                  <img src={`${getApiBase()}${shot.url}`} alt="Step screenshot" />
                                </div>
                              )}
                              <div>
                                {diff && (<><div className="mono" style={{ color: "var(--muted)" }}>AI Repair Diff</div><pre>{diff.preview}</pre></>)}
                                {errArt && !diff && (<><div className="mono" style={{ color: "var(--muted)" }}>Diagnostic Error</div><pre>{errArt.preview}</pre></>)}
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}

          {activeSite && tab === "workflows" && (
            <div>
              <h1>Workflows</h1>
              <p className="sub">Scoped to <strong>{activeSite}</strong> — trigger runs and inspect persisted selector versions.</p>
              {workflows.map((w) => (
                <div className="card" key={w.id}>
                  <div className="between">
                    <div>
                      <h2 style={{ margin: 0 }}>{w.name}</h2>
                      <p className="sub" style={{ margin: "4px 0 0" }}>{w.description}</p>
                    </div>
                    <div className="row">
                      <button className="btn" onClick={() => triggerRun(w.id)}>&#9654; Run Now</button>
                      <button className="btn btn-secondary" onClick={async () => { await apiFetch(`/workflows/${w.id}/reset-selectors`, { method: "POST" }); refreshAll(); }}>Reset Submit Selector</button>
                    </div>
                  </div>
                  <table style={{ marginTop: 12 }}>
                    <thead><tr><th>#</th><th>Step</th><th>Action</th><th>Selector</th><th>Version</th></tr></thead>
                    <tbody>
                      {w.steps.map((s) => (
                        <tr key={s.id}>
                          <td>{s.order}</td><td>{s.name}</td><td><span className="badge b-info">{s.action}</span></td>
                          <td className="mono">{s.selector || "—"}</td><td className="mono">v{s.version}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
              {workflows.length === 0 && <div className="card" style={{ color: "var(--muted)" }}>No workflows configured for {activeSite} yet.</div>}
            </div>
          )}

          {activeSite && tab === "healed" && (
            <div>
              <h1>Healed Selector History</h1>
              <p className="sub">Scoped to <strong>{activeSite}</strong> — every validated repair persisted so future runs need zero LLM calls.</p>
              <div className="card">
                <table>
                  <thead><tr><th>Step</th><th>Old &rarr; New Selector</th><th>Source</th><th>Model</th><th>DOM Reduction</th></tr></thead>
                  <tbody>
                    {healed.map((h) => {
                      const stats = (h.diff && h.diff.dom_stats) || {};
                      return (
                        <tr key={h.id}>
                          <td><strong>{h.step_name}</strong><br /><span style={{ color: "var(--muted)", fontSize: 11 }}>{h.workflow_name}</span></td>
                          <td className="mono"><span style={{ color: "var(--bad)" }}>{h.old_selector}</span><br />&rarr; <span style={{ color: "var(--ok)" }}>{h.new_selector}</span></td>
                          <td><span className="badge b-healed">{h.source}</span></td>
                          <td className="mono">{h.model}</td>
                          <td className="mono">{stats.reduction_pct ? `${stats.reduction_pct}% (${stats.est_tokens_raw}→${stats.est_tokens_pruned} tok)` : "—"}</td>
                        </tr>
                      );
                    })}
                    {healed.length === 0 && <tr><td colSpan={5} style={{ color: "var(--muted)" }}>No healed selectors recorded for {activeSite} yet.</td></tr>}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {activeSite && tab === "profiles" && (
            <div>
              <h1>Source Profiles &amp; Documents</h1>
              <p className="sub">Scoped to <strong>{activeSite}</strong> — upload PDF, JSON, or CSV documents once to power privacy-first form autofill.</p>
              <div className="card">
                <form className="row" onSubmit={handleUpload}>
                  <input type="text" placeholder="Profile Name" value={uploadName} onChange={(e) => setUploadName(e.target.value)} />
                  <input type="file" accept=".pdf,.json,.csv,.txt" onChange={(e) => setUploadFile(e.target.files[0])} />
                  <button className="btn" type="submit">Upload &amp; Extract</button>
                </form>
              </div>
              {profiles.map((p) => (
                <div className="card" key={p.id}>
                  <div className="between">
                    <strong>{p.name}</strong>
                    <span className="badge b-info">{p.kind}</span>
                  </div>
                  <pre>{JSON.stringify(p.data, null, 2)}</pre>
                </div>
              ))}
              {profiles.length === 0 && <div className="card" style={{ color: "var(--muted)" }}>No profiles uploaded for {activeSite} yet.</div>}
            </div>
          )}

          {activeSite && tab === "extension" && (
            <div>
              <h1>Chrome Extension &amp; Mapping Logs</h1>
              <p className="sub">Human-assisted form autofill companion (Manifest V3) — zero PII ever leaves your backend to the LLM.</p>
              <div className="grid-2" style={{ marginBottom: 18 }}>
                <div className="step-box"><div className="step-num">1</div><h3>Scan Active Web Form</h3><p style={{ fontSize: 13, color: "var(--muted)", margin: 0 }}>Click the extension icon on any web form to open the Side Panel. It reads labels, types, options, and skips passwords.</p></div>
                <div className="step-box"><div className="step-num">2</div><h3>Keys-Only AI Mapping</h3><p style={{ fontSize: 13, color: "var(--muted)", margin: 0 }}>Sends only field descriptors + profile <strong>key names</strong> (like <span className="mono">email, tax_id</span>) to Groq. Actual values stay local.</p></div>
                <div className="step-box"><div className="step-num">3</div><h3>Review &amp; Edit Locally</h3><p style={{ fontSize: 13, color: "var(--muted)", margin: 0 }}>Side Panel merges real values inside your browser and shows confidence scores so you can edit or uncheck any field before filling.</p></div>
                <div className="step-box"><div className="step-num">4</div><h3>MAIN-World Framework Inject</h3><p style={{ fontSize: 13, color: "var(--muted)", margin: 0 }}>Uses React/Angular native value setters + <span className="mono">_valueTracker</span> reset + custom dropdown clicks so SPA state actually updates.</p></div>
              </div>
              <div className="card">
                <h2>Recent Extension Mapping Logs</h2>
                <table>
                  <thead><tr><th>ID</th><th>Page URL</th><th>Fields</th><th>Mapped</th><th>Injected</th><th>Model</th></tr></thead>
                  <tbody>
                    {mappingLogs.map((l) => (
                      <tr key={l.id}>
                        <td className="mono">#{l.id}</td><td className="mono">{l.page_url}</td>
                        <td>{l.field_count}</td><td>{l.mapped_count}</td><td>{l.injected_count}</td><td className="mono">{l.model}</td>
                      </tr>
                    ))}
                    {mappingLogs.length === 0 && <tr><td colSpan={6} style={{ color: "var(--muted)" }}>No extension mappings logged yet. Open Chrome Extension on any form to test!</td></tr>}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "alerts" && (
            <div>
              <h1>Critical Alerts &amp; SMTP Notifications</h1>
              <p className="sub">Notify human operators immediately when a website goes down, a workflow crashes, or the circuit breaker pauses a run.</p>
              <div className="card">
                <h2>SMTP Server Configuration</h2>
                <form onSubmit={saveSmtp}>
                  <div className="form-grid">
                    <div className="form-field"><label>SMTP Host</label><input type="text" value={smtp.smtp_host} onChange={(e) => setSmtp({ ...smtp, smtp_host: e.target.value })} /></div>
                    <div className="form-field"><label>SMTP Port</label><input type="number" value={smtp.smtp_port} onChange={(e) => setSmtp({ ...smtp, smtp_port: e.target.value })} /></div>
                    <div className="form-field"><label>SMTP Username</label><input type="text" value={smtp.smtp_username} onChange={(e) => setSmtp({ ...smtp, smtp_username: e.target.value })} placeholder="ops-alerts@company.com" /></div>
                    <div className="form-field"><label>SMTP App Password {smtp.has_password ? "(saved — leave blank to keep)" : ""}</label><input type="password" value={smtp.smtp_password} onChange={(e) => setSmtp({ ...smtp, smtp_password: e.target.value })} placeholder="••••••••••••" /></div>
                    <div className="form-field"><label>From Email</label><input type="email" value={smtp.from_email} onChange={(e) => setSmtp({ ...smtp, from_email: e.target.value })} placeholder="alerts@resilientauto.io" /></div>
                    <div className="form-field"><label>Alert Recipient (To)</label><input type="email" value={smtp.to_email} onChange={(e) => setSmtp({ ...smtp, to_email: e.target.value })} placeholder="oncall@company.com" /></div>
                  </div>
                  <div className="row" style={{ marginTop: 14 }}>
                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}><input type="checkbox" checked={smtp.enabled} onChange={(e) => setSmtp({ ...smtp, enabled: e.target.checked })} /> Enable SMTP Email Delivery</label>
                    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}><input type="checkbox" checked={smtp.use_tls} onChange={(e) => setSmtp({ ...smtp, use_tls: e.target.checked })} /> Use STARTTLS</label>
                  </div>
                  <div className="row" style={{ marginTop: 14 }}>
                    <button className="btn" type="submit">Save SMTP Settings</button>
                    <button className="btn btn-secondary" type="button" onClick={testAlert}>Send Test Alert</button>
                  </div>
                </form>
              </div>

              <div className="card">
                <h2>Incident Alert Delivery Log</h2>
                <table>
                  <thead><tr><th>Severity</th><th>Site</th><th>Subject</th><th>Recipient</th><th>Status</th><th>Run</th></tr></thead>
                  <tbody>
                    {alertLogs.map((a) => (
                      <tr key={a.id}>
                        <td><span className={`badge b-${a.severity}`}>{a.severity}</span></td>
                        <td><span className="site-tag">{a.site_name || "All"}</span></td>
                        <td><strong>{a.subject}</strong>{a.error && <div style={{ color: "var(--bad)", fontSize: 11.5 }}>{a.error}</div>}</td>
                        <td className="mono">{a.recipient}</td>
                        <td><span className={`badge b-${a.delivery_status}`}>{a.delivery_status}</span></td>
                        <td className="mono">{a.run_id ? `#${a.run_id}` : "—"}</td>
                      </tr>
                    ))}
                    {alertLogs.length === 0 && <tr><td colSpan={6} style={{ color: "var(--muted)" }}>No critical alerts triggered yet. Click "Send Test Alert" above or pause a run!</td></tr>}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
