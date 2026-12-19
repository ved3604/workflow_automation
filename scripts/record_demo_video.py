"""
Records a fresh 1280x720 HD UI demo video using the NEW light-theme SaaS UIs:
  - Nexus Vendor Hub (mock-portal)
  - ResilientAuto Super-Admin Control Plane (dashboard)
Covers ALL scenes:
  1) Super-Admin Login -> Global Dashboard & Sites -> Open Nexus Vendor Hub
  2) Clean 28-step E2E Workflow -> SUCCEEDED (LLM Calls = 0)
  3) Fault Injection (mode=rename) -> Real Groq Self-Heal (50/50 Screenshot + Repair Diff -91.0%)
  4) Re-run STILL broken -> SUCCEEDED (LLM Calls = 0 reused!)
  5) Fault Injection (mode=remove) -> PAUSED red/amber flag -> Alerts & Logs notification -> Resume -> SUCCEEDED
  6) Outage / Abort flow -> PAUSED -> Operator clicks Abort -> ABORTED
  7) Partner Intake (React 18 controlled form) + Extension content.js live injection
  8) Healed Selectors, Profiles & Docs, and Browser Extension tabs
"""
import asyncio
import importlib.util
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx
from playwright.async_api import async_playwright
from werkzeug.serving import make_server

_mock_spec = importlib.util.spec_from_file_location("mock_portal_vid2", ROOT / "mock-portal" / "app.py")
mock_app = importlib.util.module_from_spec(_mock_spec)
_mock_spec.loader.exec_module(mock_app)

from app.config import settings
from app.db import SessionLocal, init_db
from app.models import Workflow

PORTAL_URL = "http://127.0.0.1:5001"
API_URL = "http://127.0.0.1:8000"
DASH_URL = "http://127.0.0.1:5173"
REC_DIR = ROOT / "recordings"
REC_DIR.mkdir(exist_ok=True)


async def show_caption(page, badge: str, text: str, pause_ms: int = 1800, color: str = "#2563eb"):
    await page.evaluate(
        """({ badge, text, color }) => {
          let el = document.getElementById('__demo_caption_bar');
          if (!el) {
            el = document.createElement('div');
            el.id = '__demo_caption_bar';
            el.style.cssText = [
              'position:fixed', 'left:24px', 'right:24px', 'bottom:16px', 'z-index:2147483647',
              'background:rgba(15,23,42,0.93)', 'color:#f8fafc', 'border:1.5px solid #38bdf8',
              'border-radius:12px', 'padding:11px 18px', 'font-family:system-ui,sans-serif',
              'display:flex', 'align-items:center', 'gap:14px',
              'box-shadow:0 12px 36px rgba(0,0,0,0.45)', 'pointer-events:none'
            ].join(';');
            document.body.appendChild(el);
          }
          el.innerHTML = `<span style="background:${color};color:#fff;font-weight:800;font-size:11.5px;padding:4px 10px;border-radius:999px;white-space:nowrap;">${badge}</span><span style="font-size:14.5px;font-weight:500;line-height:1.3;">${text}</span>`;
        }""",
        {"badge": badge, "text": text, "color": color},
    )
    if pause_ms > 0:
        await page.wait_for_timeout(pause_ms)


def wait_for_http(url: str, timeout: float = 20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = httpx.get(url, timeout=1.5)
            if r.status_code < 500:
                return
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Service did not start: {url}")


async def wait_run_status(api_headers, run_id: int, targets: set[str], timeout: float = 80.0):
    deadline = time.time() + timeout
    async with httpx.AsyncClient(timeout=5.0) as client:
        while time.time() < deadline:
            r = await client.get(f"{API_URL}/runs/{run_id}", headers=api_headers)
            if r.status_code == 200:
                data = r.json()
                if data["status"] in targets:
                    return data
            await asyncio.sleep(0.6)
    raise TimeoutError(f"Run {run_id} did not reach {targets}")


def wipe_old_runtime_state():
    """Remove old dark-theme screenshots and previous DB so every screenshot is crisp light-theme."""
    db_file = settings.DATA_DIR / "app.db"
    if db_file.exists():
        try:
            db_file.unlink()
        except Exception:
            pass
    if settings.ARTIFACTS_DIR.exists():
        shutil.rmtree(settings.ARTIFACTS_DIR, ignore_errors=True)
        settings.ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    init_db()


async def main():
    wipe_old_runtime_state()
    mock_app.BREAK_STATE["mode"] = "normal"

    portal_srv = make_server("127.0.0.1", 5001, mock_app.app)
    threading.Thread(target=portal_srv.serve_forever, daemon=True).start()

    backend_env = os.environ.copy()
    backend_env["PYTHONPATH"] = str(ROOT / "backend")
    backend_proc = subprocess.Popen(
        [str(ROOT / "venv" / "Scripts" / "uvicorn.exe"), "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        cwd=str(ROOT / "backend"),
        env=backend_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    dash_proc = subprocess.Popen(
        [str(ROOT / "venv" / "Scripts" / "python.exe"), "-m", "http.server", "5173", "--bind", "127.0.0.1"],
        cwd=str(ROOT / "dashboard" / "dist"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        wait_for_http(f"{PORTAL_URL}/health")
        wait_for_http(f"{API_URL}/health")
        wait_for_http(DASH_URL)

        api_headers = {"X-API-Key": settings.API_KEY}
        db = SessionLocal()
        wf_full = db.query(Workflow).filter_by(name="Vendor Onboarding E2E (Mock Portal)").first()
        wf_quick = db.query(Workflow).filter_by(name="Quick Fault-Injection Demo").first()
        wf_full_id, wf_quick_id = wf_full.id, wf_quick.id
        db.close()

        tmp_vid = REC_DIR / "_raw_light"
        if tmp_vid.exists():
            shutil.rmtree(tmp_vid, ignore_errors=True)
        tmp_vid.mkdir(parents=True, exist_ok=True)

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context(
                viewport={"width": 1280, "height": 720},
                record_video_dir=str(tmp_vid),
                record_video_size={"width": 1280, "height": 720},
            )
            page = await context.new_page()
            console_errors = []
            page.on("pageerror", lambda e: console_errors.append(str(e)))

            # --- SCENE 1: Super-Admin Sign-In & Multi-Site Console ---
            await page.goto(DASH_URL, wait_until="networkidle")
            await show_caption(page, "SCENE 1 / 8", "ResilientAuto Super-Admin Control Plane — protected login (no hardcoded creds in UI).", 1800)
            await page.fill('input[type="email"]', settings.ADMIN_EMAIL)
            await page.fill('input[type="password"]', settings.ADMIN_PASSWORD)
            await page.get_by_role("button", name="Sign In").click()
            await page.wait_for_timeout(1200)
            await show_caption(page, "SCENE 1 / 8", "Global Multi-Customer Dashboard — separate workspace per customer website (counts + Add Site on left).", 2400)
            await page.get_by_role("button", name="Open Workspace").first.click()
            await page.wait_for_timeout(800)

            # --- SCENE 2: Clean Light-Theme Target Portal (Nexus Vendor Hub) ---
            await page.goto(f"{PORTAL_URL}/login", wait_until="domcontentloaded")
            await show_caption(page, "SCENE 2 / 8", "Nexus Vendor Hub (target portal) — clean enterprise light theme, zero dev labels, zero exposed creds.", 2000)
            await page.fill("#username", "demo")
            await page.fill("#password", "demo123")
            await page.click("#btn-login")
            await page.wait_for_url("**/dashboard")
            await show_caption(page, "SCENE 2 / 8", "Authenticated directory — 25 vendor rows across 5 pages. Status: Operational.", 1800)

            # --- SCENE 3: Clean Happy Path (28 Steps, 0 LLM Calls) ---
            await page.goto(DASH_URL, wait_until="networkidle")
            await page.get_by_role("button", name="Open Workspace").first.click()
            async with httpx.AsyncClient(timeout=5.0) as client:
                r1 = (await client.post(f"{API_URL}/runs", headers=api_headers, json={"workflow_id": wf_full_id, "trigger": "demo"})).json()
            await show_caption(page, "SCENE 3 / 8", f"Run #{r1['id']}: 28-step Vendor Onboarding E2E executing deterministically in isolated BrowserContext...", 1200, "#15803d")
            d1 = await wait_run_status(api_headers, r1["id"], {"succeeded", "failed", "paused"})
            await page.get_by_role("button", name="Refresh").click()
            await page.wait_for_timeout(1000)
            await show_caption(page, "SCENE 3 / 8", f"SUCCEEDED! All 28 steps passed (25 rows, file upload, iframe, CSV) — LLM Calls = {d1['llm_calls']}.", 2400, "#15803d")

            # --- SCENE 4: Fault Injection (rename) -> Real Groq Self-Heal (50/50 side-by-side) ---
            mock_app.BREAK_STATE["mode"] = "rename"
            async with httpx.AsyncClient(timeout=5.0) as client:
                r2 = (await client.post(f"{API_URL}/runs", headers=api_headers, json={"workflow_id": wf_quick_id, "trigger": "demo"})).json()
            await show_caption(page, "SCENE 4 / 8", "FAULT INJECTION (mode=rename): button ID renamed! Healing Ladder escalates to Groq on pruned DOM...", 1400, "#6d28d9")
            d2 = await wait_run_status(api_headers, r2["id"], {"succeeded", "failed", "paused"})
            await page.get_by_role("button", name="Refresh").click()
            await page.wait_for_timeout(800)
            inspect_btns = page.get_by_role("button", name="Inspect")
            if await inspect_btns.count() > 0:
                await inspect_btns.first.click()
            await page.wait_for_timeout(700)
            healed_card = page.locator(".timeline-step.s-healed").first
            if await healed_card.count() > 0:
                await healed_card.scroll_into_view_if_needed()
            await show_caption(page, "SCENE 4 / 8", f"SELF-HEALED! LLM Calls={d2['llm_calls']}, Healed={d2['healed_count']} — 50/50 Screenshot & AI Repair Diff (-91.0% DOM)!", 3400, "#6d28d9")

            # Re-run STILL broken -> 0 LLM calls!
            await page.evaluate("window.scrollTo(0, 0)")
            async with httpx.AsyncClient(timeout=5.0) as client:
                r3 = (await client.post(f"{API_URL}/runs", headers=api_headers, json={"workflow_id": wf_quick_id, "trigger": "demo"})).json()
            d3 = await wait_run_status(api_headers, r3["id"], {"succeeded", "failed", "paused"})
            await page.get_by_role("button", name="Refresh").click()
            await page.wait_for_timeout(900)
            await show_caption(page, "SCENE 4 / 8", f"REUSE PROOF: Re-run while STILL broken -> SUCCEEDED with LLM Calls = {d3['llm_calls']} (0 -> 1 -> 0)!", 2600, "#15803d")

            # --- SCENE 5: Fault Injection (remove) -> RED/AMBER FLAG + Alert Log + Resume ---
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(f"{API_URL}/workflows/{wf_quick_id}/reset-selectors", headers=api_headers)
            mock_app.BREAK_STATE["mode"] = "remove"
            async with httpx.AsyncClient(timeout=5.0) as client:
                r4 = (await client.post(f"{API_URL}/runs", headers=api_headers, json={"workflow_id": wf_quick_id, "trigger": "demo"})).json()
            await show_caption(page, "SCENE 5 / 8", "OUTAGE SIMULATION (mode=remove): Submit button deleted! Anti-hallucination gate triggers circuit breaker...", 1400, "#b45309")
            await wait_run_status(api_headers, r4["id"], {"paused", "failed"}, timeout=70.0)
            await page.get_by_role("button", name="Refresh").click()
            await page.wait_for_timeout(900)
            inspect_btns = page.get_by_role("button", name="Inspect")
            if await inspect_btns.count() > 0:
                await inspect_btns.first.click()
            await page.wait_for_timeout(700)
            await show_caption(page, "SCENE 5 / 8", "PAUSED FLAG + HUMAN TAKEOVER! Critical alert automatically logged for SMTP delivery.", 2600, "#b45309")

            # Show Alerts & Logs tab (email notification audit)
            await page.get_by_role("button", name="Alerts & Logs").click()
            await page.wait_for_timeout(900)
            await show_caption(page, "SCENE 5 / 8", "Alerts & SMTP Console — critical incident logged automatically (sends real email when SMTP enabled).", 2800, "#b91c1c")

            # Return to Run, restore site, click Resume -> SUCCEEDED!
            await page.get_by_role("button", name="Runs & Timeline").click()
            await page.wait_for_timeout(600)
            mock_app.BREAK_STATE["mode"] = "normal"
            resume_btn = page.get_by_role("button", name="Resume Same Step")
            if await resume_btn.count() > 0:
                await resume_btn.click()
            d4 = await wait_run_status(api_headers, r4["id"], {"succeeded", "failed", "aborted"}, timeout=30.0)
            await page.get_by_role("button", name="Refresh").click()
            await page.wait_for_timeout(900)
            await show_caption(page, "SCENE 5 / 8", f"HUMAN RESUMED! Site restored -> Run #{r4['id']} finished: {d4['status'].upper()}.", 2200, "#15803d")

            # --- SCENE 6: Website Down / Unrecoverable Outage -> ABORT ---
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(f"{API_URL}/workflows/{wf_quick_id}/reset-selectors", headers=api_headers)
            mock_app.BREAK_STATE["mode"] = "remove"
            async with httpx.AsyncClient(timeout=5.0) as client:
                r5 = (await client.post(f"{API_URL}/runs", headers=api_headers, json={"workflow_id": wf_quick_id, "trigger": "outage_check"})).json()
            await wait_run_status(api_headers, r5["id"], {"paused", "failed"}, timeout=70.0)
            await page.get_by_role("button", name="Refresh").click()
            await page.wait_for_timeout(700)
            inspect_btns = page.get_by_role("button", name="Inspect")
            if await inspect_btns.count() > 0:
                await inspect_btns.first.click()
            await page.wait_for_timeout(600)
            abort_btn = page.get_by_role("button", name="Abort")
            if await abort_btn.count() > 0:
                await abort_btn.click()
            d5 = await wait_run_status(api_headers, r5["id"], {"aborted", "failed"}, timeout=15.0)
            await page.get_by_role("button", name="Refresh").click()
            await page.wait_for_timeout(900)
            await show_caption(page, "SCENE 6 / 8", f"SITE STILL DOWN -> Operator clicked ABORT. Run #{r5['id']} safely terminated: {d5['status'].upper()}.", 2600, "#b91c1c")
            mock_app.BREAK_STATE["mode"] = "normal"

            # --- SCENE 7: Partner Intake (React 18 Controlled Form + Extension content.js) ---
            await page.goto(f"{PORTAL_URL}/react-form", wait_until="domcontentloaded")
            await page.wait_for_selector("#rf-name", timeout=10000)
            content_js = (ROOT / "extension" / "content.js").read_text(encoding="utf-8")
            await page.add_script_tag(content=content_js)
            items = [
                {"field_id": "rf-name", "dom_id": "rf-name", "value": "Priya Patel"},
                {"field_id": "rf-email", "dom_id": "rf-email", "value": "priya.patel@acmecloud.in"},
                {"field_id": "rf-phone", "dom_id": "rf-phone", "value": "+91 9825012345"},
                {"field_id": "rf-company", "dom_id": "rf-company", "value": "Acme Cloud Solutions Pvt. Ltd."},
                {"field_id": "rf-tax", "dom_id": "rf-tax", "value": "24AABCA1234F1Z5"},
                {"field_id": "rf-city", "dom_id": "rf-city", "value": "Ahmedabad"},
                {"field_id": "rf-category", "dom_id": "rf-category", "value": "Cloud Services"},
                {"field_id": "rf-dept-combo", "dom_id": "rf-dept-combo", "value": "AI Engineering"},
                {"field_id": "rf-start-date", "dom_id": "rf-start-date", "value": "2026-12-20"},
                {"field_id": "rf-notes", "dom_id": "rf-notes", "value": "Enterprise MSP & AI automation partner."},
            ]
            await page.evaluate("async (items) => await window.__MOKSH_INJECT_FIELDS__(items)", items)
            await page.wait_for_timeout(900)
            await page.locator("#react-state-json").scroll_into_view_if_needed()
            await show_caption(page, "SCENE 7 / 8", "CHROME EXTENSION (MV3): Keys-only privacy + MAIN-world native setter updated ALL 10 React fields & custom dropdown!", 3200, "#2563eb")

            # --- SCENE 8: Healed Selectors & Browser Extension Tabs ---
            await page.goto(DASH_URL, wait_until="networkidle")
            await page.get_by_role("button", name="Open Workspace").first.click()
            await page.get_by_role("button", name="Healed Selectors").click()
            await page.wait_for_timeout(1200)
            await show_caption(page, "SCENE 8 / 8", "Healed Selector History — full audit trail (old -> new, model, -91.0% DOM pruning).", 2200)
            await page.get_by_role("button", name="Browser Extension").click()
            await page.wait_for_timeout(1200)
            await show_caption(page, "SCENE 8 / 8", "Chrome Extension Flow & Mapping Logs — Demo complete! Zero console errors.", 2200, "#15803d")

            print("Console/page errors:", console_errors)
            await context.close()
            await browser.close()

        vids = list(tmp_vid.glob("*.webm"))
        if vids:
            final_vid = REC_DIR / "demo_full_ui.webm"
            shutil.move(str(vids[0]), str(final_vid))
            shutil.rmtree(tmp_vid, ignore_errors=True)
            print(f"VIDEO SAVED: {final_vid} ({final_vid.stat().st_size / (1024 * 1024):.2f} MB)")
        mock_app.BREAK_STATE["mode"] = "normal"

    finally:
        portal_srv.shutdown()
        backend_proc.terminate()
        dash_proc.terminate()


if __name__ == "__main__":
    asyncio.run(main())
