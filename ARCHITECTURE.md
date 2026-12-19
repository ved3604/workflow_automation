# Architecture & Engineering Trade-Offs

**System:** Resilient Browser Automation & Context-Aware Form Extension (*ResilientAuto* + *Nexus Vendor Hub*)  
**Assessment:** Moksh Tech — Assignment 04 (Full Stack AI Developer)  
**Interactive Visual Walkthrough:** Open [`PROJECT_OVERVIEW.html`](PROJECT_OVERVIEW.html) in any browser  
**Recorded 8-Scene HD Demo:** [`recordings/demo_full_ui.webm`](recordings/demo_full_ui.webm) (`13.04 MB`, `1280×720`)

---

## 1. System Overview

Purely scripted browser automation breaks whenever UI identifiers drift; purely LLM-driven browser agents are slow, expensive, and unpredictable. **ResilientAuto** implements a **deterministic-first hybrid architecture** across three decoupled surfaces plus a controlled enterprise sandbox:

```mermaid
flowchart LR
    subgraph User["Operators & End Users"]
        Dash["Super-Admin Control Plane\n(React + Vite 5, :5173)\nMulti-Site · Auth · SMTP Alerts"]
        Ext["Chrome Extension (MV3)\nSide Panel, zero build step\nKeys-Only Privacy"]
    end

    subgraph Backend["FastAPI Backend (:8000)"]
        API["REST API\nDual Auth: Bearer Token + X-API-Key"]
        Mgr["RunManager\n(asyncio.Semaphore + PauseControl Events)"]
        Runner["Playwright Engine\n(Fresh BrowserContext per run)"]
        Pruner["DOM Pruner\n(Hidden strip, Modal scope, Top-40, ~2k cap)"]
        Healer["Healing Ladder\n(Modal → Fallback → Semantic → LLM)"]
        LLM["LLMClient\n(Groq primary → Gemini fallback)"]
        Notify["Alert Notifier\n(Fernet SMTP + NotificationLog)"]
        DB[("SQLAlchemy DB\nSQLite (Postgres-ready)")]
        Art[("Artifacts Store\nPNG, HTML, JSON, Diffs, CSV")]
    end

    subgraph Web["Target Sandboxes"]
        Portal["Nexus Vendor Hub (:5001)\nLight B2B SaaS + Fault-Injection API"]
    end

    Dash -->|"Bearer token, smart polling,\nsite filter, trigger, resume/abort"| API
    Ext -->|"X-API-Key, keys-only descriptors"| API
    Ext -->|"MAIN world native setter"| Portal
    API <--> DB
    API --> Mgr --> Runner
    Runner <-->|"Isolated context"| Portal
    Runner -->|"On step failure"| Healer
    Runner -->|"On pause / outage"| Notify
    Healer --> Pruner --> LLM
    API -->|"Extension map (no values!)"| LLM
    Runner --> Art
```

---

## 2. Data Model (`backend/app/models.py`)

Managed via **SQLAlchemy 2.0 ORM** (SQLite default for zero-setup local evaluation; switchable to PostgreSQL via `DATABASE_URL`). Includes a lightweight startup migration helper for additive columns (`site_name`).

| Table | Purpose |
| :--- | :--- |
| `sites` | Customer portals / websites managed by the Super-Admin console (`name`, `base_url`, `customer`, `environment`). |
| `alert_settings` | Singleton SMTP notification config (password encrypted at rest with **Fernet**). |
| `notification_logs` | Audit trail of critical incidents (website outage, circuit-breaker pause, test alerts) with delivery status (`sent`, `failed`, `logged_only`). |
| `credentials` | Fernet-encrypted login secrets referenced strictly via `{{secret:name}}` placeholders. |
| `profiles` & `documents` | Site-scoped structured JSON profiles + uploaded PDF/CSV/JSON files (`pypdf` extracted). |
| `workflows` & `steps` | Site-scoped ordered step definitions (`action`, `selector`, `fallbacks`, `intent`, `version`). |
| `runs` & `run_steps` | Per-run state (`queued\|running\|paused\|succeeded\|failed\|aborted`), `llm_calls`, `healed_count`, timings, and outputs. |
| `artifacts` | Links each failed/healed step to `screenshot.png`, `raw_dom.html`, `pruned_dom.json`, `error.txt`, `repair_diff.json`, or downloaded CSVs. |
| `healed_selectors` | Full audit trail (`old_selector`, `new_selector`, `source`, `model`, `reason`, `diff`, `success_count`). |
| `mapping_logs` | Chrome extension mapping & injection counts per page/profile. |

---

## 3. DOM Pruning Strategy & Real Measured Numbers

Raw HTML pages quickly exceed free-tier LLM token limits and dilute attention with scripts, styles, SVGs, and hidden nodes. Our pruner (`backend/app/healing/dom_pruner.py`) runs a **5-stage pipeline**:

1. **Visibility Filtering:** Drops `script`, `style`, `svg`, HTML comments, `display:none`, `visibility:hidden`, `opacity:0`, zero-rect, and `aria-hidden="true"` nodes (also eliminating hidden prompt-injection bait).
2. **Modal / Dialog Scoping:** When a visible `[role="dialog"]`, `dialog[open]`, or `[aria-modal="true"]` exists, extraction restricts strictly inside the active dialog.
3. **Interactive Whitelist:** Keeps only `a, button, input, select, textarea, [role=...], [onclick]` with exact HTML attribute names (`id`, `name`, `type`, `role`, `placeholder`, `aria-label`, `data-testid`, `text`, associated `label`, nearest `heading`). **Input/password values are never extracted.**
4. **Intent Similarity Ranking:** Tokenizes the step intent (stopwords removed), scores candidates by token overlap + stem match + semantic ID bonuses, and keeps the **top 40**.
5. **Hard Token Budget:** Caps output at **~2,000 estimated tokens** (`chars / 4`).

### Real Measured Output (Live Groq `openai/gpt-oss-120b`)

| Metric | Measured Value |
| :--- | :--- |
| Raw DOM size (`vendor/step3`, `mode=rename`) | **6,388 chars (~1,597 est. tokens)** |
| Pruned DOM payload sent to LLM | **576 chars (~144 est. tokens)** |
| **DOM Size Reduction** | **91.0% reduction** |
| Actual Groq token usage (`scripts/demo.py`) | **597 prompt + 200 completion = 797 total tokens** |
| Repaired selector chosen by LLM | `#btn-submit-vendor` → `[data-testid="confirm-onboarding-v2"]` |

*(Note: `openai/gpt-oss-120b` is a reasoning model; `GroqClient` allocates `max_tokens >= 1024` so reasoning tokens never starve the JSON `content` payload.)*

---

## 4. Deterministic-vs-AI Healing Lifecycle

```mermaid
stateDiagram-v2
    [*] --> DeterministicRun
    DeterministicRun --> Passed: Action succeeds (0 LLM calls)
    DeterministicRun --> ModalCheck: Step fails
    ModalCheck --> RetryOriginal: Visible modal dismissed (0 LLM calls)
    ModalCheck --> FallbackCheck: No modal
    FallbackCheck --> VerifyAndRetry: Stored fallback matches
    FallbackCheck --> SemanticCheck: No fallback match
    SemanticCheck --> VerifyAndRetry: Role/label locator matches (0 LLM calls)
    SemanticCheck --> LLMRepair: Exhausted deterministic tiers
    LLMRepair --> SchemaValidate: Pruned DOM + strict JSON
    SchemaValidate --> ConfidenceGate: Pydantic OK & action allowlisted
    ConfidenceGate --> LiveUniqueCheck: confidence >= 0.60
    LiveUniqueCheck --> VerifyAndRetry: count == 1 && is_visible()
    VerifyAndRetry --> HealedAndSaved: Retry succeeds -> update step (v+1)
    LLMRepair --> CircuitBreaker: Validation failed / low confidence / count != 1
    VerifyAndRetry --> CircuitBreaker: Retry failed / max_heals reached
    CircuitBreaker --> PausedForHuman: Log/SMTP Alert + asyncio.Event + screenshot
    PausedForHuman --> DeterministicRun: Resume / manual selector
    PausedForHuman --> Aborted: Abort or timeout
```

### Real Validation Catches During Live Testing
1. **Attribute Name Validation (`data_testid` → `data-testid`):** In an early live test, our pruner JSON used `data_testid` (underscore), causing Groq to propose `button[data_testid="confirm-onboarding-v2"]`. **Our live uniqueness check (`count == 1 && is_visible()`) caught and rejected it (`match_count: 0`).** Switching pruner keys to exact HTML hyphenated names fixed it cleanly.
2. **Anti-Hallucination Confidence Gate (`confidence >= 0.60`):** During a `mode=remove` outage test, the LLM attempted to substitute an unrelated header nav link (`a:has-text("Vendor Form")`) for the missing submit button. Adding an explicit system rule forbidding nav/header substitutes plus rejecting repairs with **`confidence < 0.60`** ensured missing controls cleanly trip the circuit breaker into **`paused`** and fire critical alerts.

### Verified End-to-End Runs (`recordings/demo_full_ui.webm` — Light SaaS UI)

| Run | Scenario | Final Status | `llm_calls` | `healed` | Alert Logged |
| :---: | :--- | :---: | :---: | :---: | :---: |
| `#1` | Clean 28-step E2E (login, 5-page table / 25 rows, 3-page form w/ upload, iframe, CSV) | `succeeded` | **0** | 0 | No |
| `#2` | `BREAK MODE: rename` (`#btn-submit-vendor` renamed & relabeled) | `succeeded` | **1** | 1 | No |
| `#3` | Portal **still broken** (`rename`) — re-run workflow | `succeeded` | **0** | 0 | No |
| `#4` | `BREAK MODE: remove` → `paused` → Human clicked **Resume Same Step** (portal restored) | `succeeded` | 2 | 0 | **Yes (`critical`)** |
| `#5` | `BREAK MODE: remove` → `paused` → Human clicked **Abort** (outage ongoing) | `aborted` | 2 | 0 | **Yes (`critical`)** |

*(Also verified in `scripts/demo.py`: `BREAK MODE: modal` dismissed 4 unexpected overlay modals with **`0` LLM calls**.)*

---

## 5. Chrome Extension (MV3) & Reactive Framework Injection

### Why `element.value = "x"` Fails in React / Angular
React overrides native input `value` setters and maintains an internal `_valueTracker` on controlled DOM nodes. Directly setting `el.value = "Priya"` mutates visible text **without** updating React's internal state — so submitting the form drops the value.

### How `extension/content.js` Solves It
1. Runs inside **`world: "MAIN"`** via `chrome.scripting.executeScript`, accessing the page's actual JS/React context.
2. Calls the **native prototype setter**:
   ```js
   Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, value);
   ```
3. Resets React's internal `el._valueTracker.setValue(lastValue)` when present.
4. Dispatches bubbling `input`, `change`, and `blur` events.
5. Handles `<select>` (by value or visible text), custom dropdowns (`role="combobox"` click + match `role="option"`), `<input type="date">` (ISO `YYYY-MM-DD`), checkboxes, and `contenteditable`.
6. **Human-in-the-loop review:** Side panel renders an editable table with confidence scores and checkboxes before injecting.

*(Verified automatically by `tests/test_extra_coverage.py::test_extension_content_js_updates_react_controlled_state` asserting React's live state JSON updates all 10 fields.)*

---

## 6. Super-Admin Control Plane, Alerts & Smart Polling

- **Dual Authentication:** Control Plane UI uses HMAC-signed **Bearer tokens** (`POST /auth/login`) with **no credentials exposed on the login page**; headless runners, `pytest`, and the Chrome Extension keep using **`X-API-Key`**.
- **Site-First Multi-Customer UX:** Global console displays aggregate site counts, **`+ Add Customer Site`** in the left panel, and **`Alerts & SMTP`**. Selecting any customer website switches the sidebar to that site's scoped `Runs & Timeline`, `Workflows`, `Healed Selectors`, `Profiles & Docs`, `Browser Extension`, and `Alerts & Logs`.
- **Smart Conditional Polling:** Dashboard fetches once on navigation/site switch (zero idle log spam!) and enables 2.5-second auto-polling **only while a run is actively `queued` or `running`**, with a manual **`↻ Refresh`** button.
- **SMTP Critical Alerts (`notifier.py`):** Circuit-breaker pauses and unrecoverable site outages ALWAYS persist to `notification_logs` and deliver real HTML/text alerts via `smtplib` (STARTTLS) when SMTP is enabled with a Fernet-encrypted password.
- **Side-by-Side 50/50 Artifacts:** Fixed CSS grid (`minmax(0, 1fr) minmax(0, 1fr)`) with wrapped `<pre>` blocks ensures screenshots and repair diffs render cleanly side by side.

---

## 7. Security Considerations & Threat Model

| Risk | Mitigation Implemented |
| :--- | :--- |
| **Credential leakage to LLM** | Encrypted at rest with **Fernet** (`FERNET_KEY`). Workflows hold only `{{secret:name}}` placeholders resolved strictly inside the Playwright runner. |
| **PII leakage via Chrome Extension** | **Keys-only mapping invariant:** `POST /extension/map` sends the LLM **only field descriptors and profile key names** — **never values**. Proven by `tests/test_api.py::test_extension_map_sends_only_keys_never_values`. |
| **Indirect Prompt Injection** | Hidden nodes (including real honeypot bait in `mock-portal/templates/base.html`) stripped by pruner. DOM JSON wrapped in `<UNTRUSTED_PAGE_DATA>` with closing-tag escaping. Strict **Pydantic** schema + action allowlist (`click\|fill\|select\|check`) + `confidence >= 0.60` + rejects `javascript:`, `<script`, `eval(`, `alert(`. |
| **Over-broad Extension Permissions** | Chrome MV3 least privilege: `activeTab`, `scripting`, `storage`, `sidePanel`. `host_permissions` restricted strictly to `http://localhost:8000/*` (**no `<all_urls>`**). Skips password/hidden/file inputs. |
| **Admin & API Protection** | `X-API-Key` or HMAC-signed Bearer token required on all operational routes. `.env`, `dashboard/.env`, and local DBs excluded via `.gitignore`. |

---

## 8. Test Coverage (`18 / 18` Passed)

- `tests/test_pruner.py` — Intent ranking, modal scoping, token cap (`<= 2000`)
- `tests/test_healer.py` — Action allowlist rejects `eval`/`goto`, prompt-injection escaping, JSON fence extraction, Fernet roundtrip, `{{secret:name}}` resolution, fake LLM call tracking
- `tests/test_api.py` — Public `/health`, `X-API-Key` enforcement, **extension keys-only privacy invariant**
- `tests/test_engine.py` — Full 28-step E2E (`0 → 1 → 0`), 5-page pagination (25 rows), **concurrent dual-user cookie isolation** (`demo` vs `alice`)
- `tests/test_extra_coverage.py` — `move` self-heal, human `manual_selector` persistence (`source="human"`), human `abort`, `storage_state` session persistence, JSON/CSV profile upload, **live React 18 controlled-state injection via `extension/content.js`**

---

## 9. Trade-Offs, Limitations & Production Roadmap

| Current Choice (Assignment Scope) | Trade-Off | Production Upgrade Path |
| :--- | :--- | :--- |
| SQLite default DB | Zero setup; single-writer lock under heavy load | Swap `DATABASE_URL` to PostgreSQL + Alembic migrations |
| In-memory `asyncio.Event` for pause/resume | Simple & instant locally; lost on restart | Durable worker queue (**Redis + Celery / Temporal**) + serialized `storage_state` |
| Conditional 2.5s polling | Zero idle spam & no WS reconnect bugs | WebSocket / SSE push updates |
| Reasoning LLM (`openai/gpt-oss-120b`) | High accuracy; needs `max_tokens >= 1024` | Route easy repairs to fast non-reasoning model first; escalate only on failure |
| Single-frame Extension scan | Covers SPAs & custom comboboxes | Add `allFrames: true` + risky-action approval gate (`/delete\|pay\|wire/i`) + Playwright Trace Viewer ZIP export |
| Local verification vs Docker | Docker/WSL2 not installed on dev host | Run `docker-compose up --build` in Linux/CI container host (dashboard on CDN/Vercel, Playwright worker on ECS/Fly/Railway) |
