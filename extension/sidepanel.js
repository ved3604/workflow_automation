const $ = (id) => document.getElementById(id);

let profilesCache = [];
let currentScan = null;
let currentMappings = [];
let currentModel = "";

function setStatus(msg) {
  $("status-bar").textContent = msg;
}

async function getConfig() {
  const backendUrl = $("backend-url").value.trim().replace(/\/$/, "");
  const apiKey = $("api-key").value.trim();
  return { backendUrl, apiKey };
}

async function init() {
  const stored = await chrome.storage.local.get(["backendUrl", "apiKey"]);
  if (stored.backendUrl) $("backend-url").value = stored.backendUrl;
  if (stored.apiKey) $("api-key").value = stored.apiKey;
  if (stored.apiKey) loadProfiles();
}

$("btn-save-cfg").addEventListener("click", async () => {
  const cfg = await getConfig();
  await chrome.storage.local.set(cfg);
  setStatus("Saved backend configuration locally.");
});

async function loadProfiles() {
  const { backendUrl, apiKey } = await getConfig();
  if (!apiKey) {
    setStatus("Enter API_KEY from .env first.");
    return;
  }
  try {
    const resp = await fetch(`${backendUrl}/profiles`, {
      headers: { "X-API-Key": apiKey },
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    profilesCache = await resp.json();
    const sel = $("profile-select");
    sel.innerHTML = "";
    for (const p of profilesCache) {
      const opt = document.createElement("option");
      opt.value = String(p.id);
      opt.textContent = `${p.name} (${p.kind})`;
      sel.appendChild(opt);
    }
    setStatus(`Loaded ${profilesCache.length} profile(s).`);
  } catch (err) {
    setStatus(`Failed to load profiles: ${err.message}`);
  }
}

$("btn-load-profiles").addEventListener("click", loadProfiles);

async function getActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.id) throw new Error("No active browser tab.");
  return tab;
}

$("btn-analyze").addEventListener("click", async () => {
  const profileId = Number($("profile-select").value);
  const profile = profilesCache.find((p) => p.id === profileId);
  if (!profile) {
    setStatus("Load and select a source profile first.");
    return;
  }
  const { backendUrl, apiKey } = await getConfig();
  try {
    setStatus("Scanning form fields on active tab...");
    const tab = await getActiveTab();
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["content.js"],
    });
    const [{ result: scan }] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => window.__MOKSH_SCAN_FIELDS__(),
    });
    currentScan = scan;
    if (!scan || !scan.fields || scan.fields.length === 0) {
      setStatus("No visible fillable form fields found on this page.");
      return;
    }

    setStatus(`Found ${scan.fields.length} field(s). Requesting keys-only AI mapping...`);
    const resp = await fetch(`${backendUrl}/extension/map`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-API-Key": apiKey,
      },
      body: JSON.stringify({
        profile_id: profile.id,
        page_url: scan.page_url,
        fields: scan.fields,
      }),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    currentModel = data.model || "";

    // PRIVACY TRICK: Merge profile VALUES strictly locally inside the extension!
    const profileData = profile.data || {};
    currentMappings = (data.mappings || []).map((m) => {
      const f = scan.fields.find((x) => x.field_id === m.field_id) || {};
      return {
        field_id: m.field_id,
        dom_id: f.dom_id || m.field_id,
        label: f.label || f.name || m.field_id,
        profile_key: m.profile_key,
        confidence: m.confidence,
        value: profileData[m.profile_key] !== undefined ? String(profileData[m.profile_key]) : "",
        include: true,
      };
    });

    renderReviewTable();
    setStatus(`Mapped ${currentMappings.length} / ${scan.fields.length} field(s). Review values and click Inject.`);
  } catch (err) {
    setStatus(`Analyze error: ${err.message}`);
  }
});

function renderReviewTable() {
  $("review-section").classList.remove("hidden");
  $("model-meta").textContent = `Model: ${currentModel} · Review/edit before filling`;
  const list = $("mapping-list");
  list.innerHTML = "";
  currentMappings.forEach((m, i) => {
    const div = document.createElement("div");
    div.className = "map-item";
    div.innerHTML = `
      <div class="map-head">
        <label style="display:flex;align-items:center;gap:5px;margin:0;color:#e2e8f0;">
          <input type="checkbox" data-idx="${i}" class="chk-inc" ${m.include ? "checked" : ""} />
          <span class="map-label">${escapeHtml(m.label)}</span>
        </label>
        <span class="map-conf">${escapeHtml(m.profile_key)} (${Math.round(m.confidence * 100)}%)</span>
      </div>
      <input type="text" data-idx="${i}" class="inp-val" value="${escapeAttr(m.value)}" />
    `;
    list.appendChild(div);
  });
  list.querySelectorAll(".chk-inc").forEach((el) => {
    el.addEventListener("change", (e) => {
      currentMappings[Number(e.target.dataset.idx)].include = e.target.checked;
    });
  });
  list.querySelectorAll(".inp-val").forEach((el) => {
    el.addEventListener("input", (e) => {
      currentMappings[Number(e.target.dataset.idx)].value = e.target.value;
    });
  });
}

$("btn-inject").addEventListener("click", async () => {
  const selected = currentMappings.filter((m) => m.include && m.value !== "");
  if (!selected.length) {
    setStatus("No fields selected for injection.");
    return;
  }
  try {
    const tab = await getActiveTab();
    // Execute inside world:"MAIN" so React/Angular internal state trackers & setters fire reliably!
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["content.js"],
      world: "MAIN",
    });
    const [{ result }] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      world: "MAIN",
      func: (items) => window.__MOKSH_INJECT_FIELDS__(items),
      args: [selected],
    });
    const okCount = (result || []).filter((r) => r.ok).length;
    const failCount = (result || []).length - okCount;
    setStatus(`Injected ${okCount}/${selected.length} field(s) (world: MAIN). Failed: ${failCount}`);

    // Record injection telemetry to backend
    const { backendUrl, apiKey } = await getConfig();
    fetch(`${backendUrl}/mapping-logs`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": apiKey },
      body: JSON.stringify({
        profile_id: Number($("profile-select").value) || null,
        page_url: currentScan ? currentScan.page_url : "",
        field_count: currentScan ? currentScan.fields.length : 0,
        mapped_count: currentMappings.length,
        injected_count: okCount,
        model: currentModel,
        mappings: result || [],
      }),
    }).catch(() => {});
  } catch (err) {
    setStatus(`Inject error: ${err.message}`);
  }
});

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function escapeAttr(s) {
  return escapeHtml(s);
}

init();
