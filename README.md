<div align="center">

# ResilientAuto

### AI-Assisted Browser Automation &amp; Context-Aware Form Extension

*Deterministic-first Playwright execution · 4-tier self-healing · Privacy-first Chrome MV3 autofill · Multi-site Super-Admin control plane · SMTP critical alerts*

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Playwright](https://img.shields.io/badge/Playwright-Async-2EAD33?style=for-the-badge&logo=playwright&logoColor=white)](https://playwright.dev/python/)
[![React](https://img.shields.io/badge/React-18-61DAFB?style=for-the-badge&logo=react&logoColor=0B1120)](https://react.dev/)
[![Vite](https://img.shields.io/badge/Vite-5-646CFF?style=for-the-badge&logo=vite&logoColor=white)](https://vitejs.dev/)
[![Chrome Extension](https://img.shields.io/badge/Chrome-Manifest_V3-4285F4?style=for-the-badge&logo=googlechrome&logoColor=white)](https://developer.chrome.com/docs/extensions/mv3/)
<br />
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-D71F00?style=for-the-badge&logo=sqlalchemy&logoColor=white)](https://www.sqlalchemy.org/)
[![SQLite](https://img.shields.io/badge/SQLite-Postgres_Ready-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Groq](https://img.shields.io/badge/LLM-Groq_gpt--oss--120b-F55036?style=for-the-badge)](https://groq.com/)
[![Gemini](https://img.shields.io/badge/Fallback-Gemini_Flash_Lite-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white)](https://ai.google.dev/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://www.docker.com/)
[![Pytest](https://img.shields.io/badge/Tests-18%2F18_Passed-22C55E?style=for-the-badge&logo=pytest&logoColor=white)](tests/)

<br />

**[Interactive HTML Overview](PROJECT_OVERVIEW.html)** · **[Architecture &amp; Trade-Offs](ARCHITECTURE.md)** · **[Watch 8-Scene HD Demo Video](recordings/demo_full_ui.webm)** · **[API Docs (Swagger)](#local-services--credentials)**

---

</div>

## Verified Engineering Metrics

| Metric | Result | Significance |
| :---: | :---: | :--- |
| **LLM Call Lifecycle** | **`0 → 1 → 0`** | Clean run: `0` calls · Broken DOM: `1` heal call · Next run (still broken): `0` calls |
| **DOM Pruning Reduction** | **`91.0%`** | `6,388 chars (~1,597 est. tok)` → **`576 chars (~144 est. tok)`** |
| **Groq Live Token Usage** | **`797 tokens`** | `597 prompt + 200 completion` via `openai/gpt-oss-120b` |
| **Automated Test Suite** | **`18 / 18 Passed`** | Privacy invariant, cookie isolation, E2E, fault injection, React 18 injection |
| **UI Runtime Errors** | **`0`** | Verified across all 8 recorded scenes in a fresh 1280×720 Chromium browser |
| **Demo Recording** | **`13.04 MB`** | Full HD walkthrough saved at [`recordings/demo_full_ui.webm`](recordings/demo_full_ui.webm) |

---

## Why This Exists

Operations teams execute repetitive, multi-step workflows across third-party web portals every day:

- **Purely scripted automation** is fast and cheap — *until* a single CSS ID changes and crashes the pipeline.
- **Purely LLM-driven browser agents** adapt flexibly — *but* calling an LLM on every click is too slow, costly, and unpredictable for production.

**ResilientAuto delivers the practical production middle ground:** deterministic execution by default, AI repair *only* when the UI breaks (validated live and saved permanently), human takeover with SMTP alerts when outages hit, and a privacy-first Chrome extension that assists operators directly on live forms.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Client["User & Operator Surfaces"]
        Dash["Super-Admin Control Plane\nReact + Vite 5 (:5173)\nMulti-Site · Auth · SMTP Alerts"]
        Ext["Chrome Extension (MV3)\nSide Panel · Zero Build Step\nKeys-Only Privacy"]
    end

    subgraph Core["FastAPI Automation Backend (:8000)"]
        API["REST API\nDual Auth: Bearer + X-API-Key"]
        Mgr["RunManager\nSemaphore + Pause Events"]
        PW["Async Playwright Engine\nFresh BrowserContext / Run"]
        Pruner["DOM Pruner\nModal Scope · Top-40 · 2k Cap"]
        Healer["4-Tier Healing Ladder\nPydantic · Conf >= 0.60"]
        LLM["LLMClient\nGroq → Gemini Fallback"]
        SMTP["SMTP Alert Notifier\nFernet + Audit Log"]
        DB[("SQLAlchemy DB\nSQLite / Postgres-Ready")]
    end

    subgraph Target["Controlled B2B Sandbox"]
        Portal["Nexus Vendor Hub (:5001)\nLight SaaS + /admin/break API"]
    end

    Dash -->|"Bearer token · Smart polling"| API
    Ext -->|"X-API-Key · Keys-only map"| API
    Ext -->|"MAIN-world native setter"| Portal
    API <--> DB
    API --> Mgr --> PW
    PW <-->|"Isolated cookies"| Portal
    PW -->|"On failure"| Healer --> Pruner --> LLM
    PW -->|"On pause / outage"| SMTP
    API -->|"No PII values!"| LLM
```

---

## Core Modules

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>Automation Backend (<code>backend/</code>)</h3>
      <ul>
        <li><strong>Async Playwright Engine:</strong> 12 actions (<code>goto</code>, <code>click</code>, <code>fill</code>, <code>select</code>, <code>check</code>, <code>upload</code>, <code>download</code>, <code>wait_for</code>, <code>switch_frame</code>, <code>handle_dialog</code>, <code>assert_text</code>, paginated <code>extract_table</code>).</li>
        <li><strong>True Isolation:</strong> Fresh <code>BrowserContext</code> per run (zero cookie/storage bleed) + optional <code>storage_state</code> reuse.</li>
        <li><strong>Guardrails &amp; HITL:</strong> Circuit breaker pauses run via <code>asyncio.Event</code> for <em>Resume</em>, <em>Manual Selector</em>, or <em>Abort</em>.</li>
        <li><strong>Audit Artifacts:</strong> Failure/heal screenshot, raw HTML, pruned DOM JSON, error log, and repair diff.</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h3>Chrome Extension MV3 (<code>extension/</code>)</h3>
      <ul>
        <li><strong>Zero Build Step:</strong> Vanilla JS Side Panel — loads unpacked straight into Chrome.</li>
        <li><strong>Keys-Only Privacy Invariant:</strong> Sends <em>only</em> field descriptors + profile <strong>key names</strong> to the LLM (never PII values).</li>
        <li><strong>Human Review Before Fill:</strong> Editable mapping table with confidence scores &amp; checkboxes.</li>
        <li><strong>Modern SPA Safe:</strong> Runs in <code>world: "MAIN"</code> using native prototype setters, React <code>_valueTracker</code> reset, bubbling events, and custom <code>role="combobox"</code> dropdown support.</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>Super-Admin Control Plane (<code>dashboard/</code>)</h3>
      <ul>
        <li><strong>Light Enterprise SaaS UI:</strong> Site-first navigation with global counts and left-panel <code>+ Add Customer Site</code>.</li>
        <li><strong>Dual Auth:</strong> Admin Sign-In (<code>POST /auth/login</code>, HMAC-signed Bearer token) with zero credentials printed on screen.</li>
        <li><strong>Smart Conditional Polling:</strong> Zero idle log spam — auto-polls every 2.5s <em>only</em> while runs are queued/running.</li>
        <li><strong>Alerts &amp; SMTP Console:</strong> Fernet-encrypted SMTP settings, test-alert button, and incident delivery audit log.</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h3>Nexus Vendor Hub (<code>mock-portal/</code>)</h3>
      <ul>
        <li><strong>Authentic B2B Portal:</strong> Light-theme Flask sandbox — clean login, 5-page directory (25 rows), 3-page onboarding form (dropdown, date, checkbox, file upload), iframe verification, CSV export.</li>
        <li><strong>Partner Intake (React 18):</strong> Controlled inputs, custom dropdown, date picker, and collapsible submission payload preview.</li>
        <li><strong>Fault-Injection API:</strong> <code>/admin/break?mode=rename|move|modal|remove</code> &amp; <code>/admin/reset</code>.</li>
        <li><strong>Injection Honeypot:</strong> Hidden prompt-injection bait proving pruner &amp; allowlist defenses.</li>
      </ul>
    </td>
  </tr>
</table>

---

## 4-Tier Self-Healing Ladder

Cheapest and safest recovery always runs first — the LLM is strictly a last resort:

| Tier | Mechanism | LLM Cost | Safety Check |
| :---: | :--- | :---: | :--- |
| **0** | **Blocking Modal Detector** — dismisses unexpected `[role="dialog"]` overlays | `0 calls` | Unique visible dismiss control |
| **1** | **Stored Fallbacks** — tries previously working selectors | `0 calls` | `count == 1 && is_visible()` |
| **2** | **Semantic Playwright Locators** — `role=button` / `label=` from step intent | `0 calls` | `count == 1 && is_visible()` |
| **3** | **Validated LLM Repair** — Groq (→ Gemini fallback) on pruned DOM | `1 call` | `<UNTRUSTED_PAGE_DATA>` · Pydantic allowlist · **`confidence >= 0.60`** · `count == 1` · **saved only after retry succeeds** |

### Two Real Bugs Caught Live by Our Own Guardrails
1. **Invalid attribute rejected:** Early pruner JSON used `data_testid` (underscore), causing Groq to emit `button[data_testid="..."]`. Our live `count == 1` validator caught & rejected it (`match_count: 0`); switching to exact HTML `data-testid` fixed healing on the first try.
2. **Nav-link hallucination blocked:** During a `mode=remove` outage, the LLM tried substituting the header link `Vendor Form`. Adding an anti-hallucination rule + **`confidence >= 0.60`** gate forced outages to cleanly **PAUSE** and log a critical operator alert.

---

## Verified 8-Scene Demo Proof

Watch the full recording in [`recordings/demo_full_ui.webm`](recordings/demo_full_ui.webm) (or embedded inside [`PROJECT_OVERVIEW.html`](PROJECT_OVERVIEW.html)):

| Run | Scenario | Status | LLM Calls | Healed | Alert Logged |
| :---: | :--- | :---: | :---: | :---: | :---: |
| `#1` | Clean 28-step E2E (login, 25 paginated rows, upload, iframe, CSV) | `succeeded` | **`0`** | `0` | — |
| `#2` | `BREAK: rename` (`#btn-submit-vendor` → `[data-testid="confirm-onboarding-v2"]`) | `succeeded` | **`1`** | `1` | — |
| `#3` | Portal **still broken** (`rename`) — saved fix reused | `succeeded` | **`0`** | `0` | — |
| `#4` | `BREAK: remove` → `paused` → Human clicked **Resume** | `succeeded` | `2` | `0` | **`critical`** |
| `#5` | `BREAK: remove` → `paused` → Human clicked **Abort** | `aborted` | `2` | `0` | **`critical`** |

*Also verified via `pytest` (**18/18**): `BREAK: modal` (4 modals dismissed with `0` LLM calls), `BREAK: move`, `manual_selector` takeover (`source="human"`), `storage_state` persistence, JSON/CSV uploads, dual-user cookie isolation, keys-only extension privacy, and live React 18 controlled-state injection.*

---

## Security & Privacy Highlights

| Threat | Implemented Defense |
| :--- | :--- |
| **Credential exposure to LLM** | Fernet-encrypted DB secrets referenced only as `{{secret:name}}`, resolved inside the runner |
| **PII leakage via Extension** | `POST /extension/map` sends only descriptors + profile **key names** (verified by spy test) |
| **Indirect Prompt Injection** | Hidden nodes stripped · `<UNTRUSTED_PAGE_DATA>` delimiters · closing-tag escaping · Pydantic allowlist (`click\|fill\|select\|check`) · blocks `eval(`/`javascript:`/`alert(` |
| **Broad Extension Permissions** | MV3 least privilege: `activeTab`, `scripting`, `storage`, `sidePanel` · `host_permissions` ONLY `http://localhost:8000/*` (**no `<all_urls>`**) |
| **Unauthorized Access** | Admin UI uses HMAC-signed Bearer token · Runners & Extension use `X-API-Key` |

---

## Repository Structure

```text
workflow_automation/
├── backend/                # FastAPI API, async Playwright engine, pruner, healer, LLM client, SMTP notifier, Dockerfile
├── mock-portal/            # Nexus Vendor Hub (light B2B SaaS sandbox + /admin/break fault injection)
├── dashboard/              # React + Vite 5 Super-Admin Control Plane (light theme, multi-site, SMTP, auth)
├── extension/              # Chrome MV3 Side Panel Extension (vanilla JS, zero build step, keys-only privacy)
├── recordings/
│   └── demo_full_ui.webm   # Recorded 8-scene 1280x720 HD UI walkthrough (13.04 MB)
├── scripts/                # start_all.ps1 · demo.py · record_demo_video.py
├── tests/                  # 18 automated pytest tests (unit, security, API, E2E, isolation, React 18)
├── data/demo_metrics.json  # Measured live Groq DOM pruning & token stats (no secrets)
├── PROJECT_OVERVIEW.html   # Self-contained visual A-to-Z explanation + embedded video player
├── ARCHITECTURE.md         # Full technical design, Mermaid diagrams, real metrics & trade-offs
├── docker-compose.yml      # Containerized setup using official Playwright base image
├── pytest.ini              # Zero-config pytest runner
├── .env.example            # Safe environment template
└── .gitignore              # Keeps .env, venv/, node_modules/, runtime DBs out of Git
```

---

## Quickstart (Windows PowerShell)

```powershell
# 1. Copy env template & add your Groq/Gemini API key + FERNET_KEY
Copy-Item .env.example .env

# 2. Install Python dependencies + Playwright Chromium
.\venv\Scripts\pip.exe install -r backend\requirements.txt -r mock-portal\requirements.txt
.\venv\Scripts\playwright.exe install chromium

# 3. Install Dashboard dependencies
cd dashboard; npm install; cd ..

# 4. Launch all 3 services (Nexus Portal :5001, Backend :8000, Dashboard :5173)
.\scripts\start_all.ps1

# 5. Run the complete test suite (18/18)
.\venv\Scripts\pytest.exe -v
```

### Local Services & Credentials

| Service | URL | Access |
| :--- | :--- | :--- |
| **Super-Admin Control Plane** | http://localhost:5173 | Default env login: `admin@resilientauto.io` / `Admin@123` |
| **FastAPI Backend & Swagger** | http://localhost:8000/docs | `X-API-Key` (from `.env`) or Bearer token |
| **Nexus Vendor Hub** | http://localhost:5001 | Demo accounts: `demo / demo123` or `alice / alice123` |
| **Partner Intake (React Form)** | http://localhost:5001/react-form | Extension autofill target |

### Load the Chrome Extension (Unpacked)

1. Open **`chrome://extensions`** → enable **Developer mode**
2. Click **Load unpacked** → select **`extension/`**
3. Open `http://localhost:5001/react-form` → click the toolbar icon to open the **Side Panel**
4. Save Backend URL (`http://localhost:8000`) & `API_KEY` from `.env` → **Load Profiles** → **Analyze** → review/edit → **Inject Selected Fields**

### Docker Compose (Reviewer Option)

> **Transparency note:** Docker Desktop / WSL2 is not installed on the local development PC, so full testing & video recording were performed **locally on Windows (Python 3.12.4 + Node 18.20.4)**. Clean `docker-compose.yml` + Dockerfiles are provided for Linux/Docker reviewers:

```bash
cp .env.example .env
docker-compose up --build
```

---

<div align="center">

**Built with care by [Ved Patel](https://github.com/ved3604) for Moksh Tech — Assignment 04**

*Full Stack AI Developer Assessment*

</div>
