# Resilient Browser Automation & Context-Aware Form Extension

**Moksh Tech — Assignment 04 (Full Stack AI Developer Assessment)**

> **Quick Visual Guide:** Open [`PROJECT_OVERVIEW.html`](PROJECT_OVERVIEW.html) in your browser for a complete A-to-Z visual walkthrough + embedded demo video player!  
> **Recorded 8-Scene HD Demo:** [`recordings/demo_full_ui.webm`](recordings/demo_full_ui.webm) (`13.04 MB`, `1280×720`)

---

## What's Inside

1. **Deterministic-First Playwright Backend (`backend/`)**: Runs multi-step web workflows with **zero LLM calls** on the happy path; invokes AI **only** on UI failures via a 4-tier healing ladder, validates repairs against the live DOM (including `confidence >= 0.60` anti-hallucination gate), persists fixes so subsequent runs need zero LLM calls again, supports circuit-breaker pause/resume/abort, **dual auth** (`Bearer` + `X-API-Key`), **multi-site data scoping**, and **Fernet-encrypted SMTP critical alerts**.
2. **Privacy-First Chrome MV3 Extension (`extension/`)**: Inspects live web forms, sends **only field descriptors + profile key names (never values!)** to the LLM, lets the user review/edit locally, and reliably injects values into React/Angular controlled inputs (`world: "MAIN"` native setter + `_valueTracker` reset), custom `role="combobox"` dropdowns, and date pickers.
3. **Super-Admin Control Plane (`dashboard/`)**: Clean light-theme React + Vite 5 SaaS console with Admin Login, multi-customer workspace switcher, left-panel `+ Add Customer Site`, smart conditional polling, 50/50 side-by-side screenshots & repair diffs, human takeover controls, healed-selector history, profile uploads, extension guide/logs, and **Alerts & SMTP** console.
4. **Nexus Vendor Hub (`mock-portal/`)**: Clean light-theme B2B vendor portal sandbox featuring auth, 5-page paginated directory (25 rows), 3-page onboarding form (dropdown, date, checkbox, file upload), iframe verification, CSV export, React 18 Partner Intake form, hidden prompt-injection honeypot, and `/admin/break?mode=rename|move|modal|remove`.

---

## 5-Command Local Quickstart (Windows / PowerShell)

```powershell
# 1. Configure environment (copy template and add your Groq/Gemini key + FERNET_KEY)
Copy-Item .env.example .env

# 2. Install Python dependencies + Playwright Chromium
.\venv\Scripts\pip.exe install -r backend\requirements.txt -r mock-portal\requirements.txt
.\venv\Scripts\playwright.exe install chromium

# 3. Install Dashboard dependencies
cd dashboard; npm install; cd ..

# 4. Launch Nexus Vendor Hub (:5001), Backend API (:8000), and Control Plane (:5173)
.\scripts\start_all.ps1

# 5. Run the automated 6-step Fault-Injection Proof (optional)
.\venv\Scripts\python.exe scripts\demo.py
```

### Services & Local Credentials
| Service | URL |
| :--- | :--- |
| **Super-Admin Control Plane** | `http://localhost:5173` *(default env login: `admin@resilientauto.io` / `Admin@123`, configurable in `.env`)* |
| **FastAPI Backend & Swagger** | `http://localhost:8000/docs` |
| **Nexus Vendor Hub** | `http://localhost:5001` *(demo accounts: `demo / demo123` or `alice / alice123`)* |
| **Partner Intake (React Form)** | `http://localhost:5001/react-form` |

---

## Loading the Chrome Extension (Zero Build Step)

1. Open Chrome → **`chrome://extensions`** → enable **Developer mode**
2. Click **Load unpacked** → select **`extension/`**
3. Open `http://localhost:5001/react-form` → click the extension icon to open the **Side Panel**
4. Enter Backend URL (`http://localhost:8000`) and `API_KEY` from `.env` → **Save** → **Load Profiles** → select **Acme Cloud Solutions (Vendor)** → **Analyze** → review/edit → **Inject Selected Fields**

---

## Running Tests (`18 / 18` Passed)

```powershell
.\venv\Scripts\pytest.exe -v
```

---

## Docker Compose (Reviewer Option)

> **Honest note:** Docker Desktop / WSL2 is not installed on the local development machine, so this assignment was built and verified **locally on Windows (Python 3.12 + Node 18)**. Clean `docker-compose.yml` + Dockerfiles are provided for reviewers running Docker:

```bash
cp .env.example .env
docker-compose up --build
```

---

## Key Documentation
- [`PROJECT_OVERVIEW.html`](PROJECT_OVERVIEW.html) — Self-contained A-to-Z visual guide with embedded demo video player
- [`ARCHITECTURE.md`](ARCHITECTURE.md) — System design, Mermaid diagrams, real measured metrics, security & trade-offs
- [`recordings/demo_full_ui.webm`](recordings/demo_full_ui.webm) — 8-scene HD UI walkthrough recording
