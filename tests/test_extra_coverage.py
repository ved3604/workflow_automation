import asyncio
import importlib.util
import io
import json
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from playwright.async_api import async_playwright
from werkzeug.serving import make_server

ROOT = Path(__file__).resolve().parents[1]
_mock_spec = importlib.util.spec_from_file_location("mock_portal_extra", ROOT / "mock-portal" / "app.py")
mock_app = importlib.util.module_from_spec(_mock_spec)
_mock_spec.loader.exec_module(mock_app)

from app.config import settings
from app.db import SessionLocal, init_db
from app.engine.runner import PauseControl, WorkflowRunner
from app.llm.client import FakeLLMClient
from app.main import app as fastapi_app
from app.models import HealedSelector, Run, Step, Workflow


@pytest.fixture(scope="module")
def mock_portal_extra():
    server = make_server("127.0.0.1", 5001, mock_app.app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.3)
    yield "http://127.0.0.1:5001"
    server.shutdown()


def _reset_quick_submit(db):
    wf = db.query(Workflow).filter_by(name="Quick Fault-Injection Demo").first()
    for s in wf.steps:
        if "Submit Vendor Registration" in (s.name or ""):
            s.selector = "#btn-submit-vendor"
            s.fallbacks = []
            s.version = 1
    db.commit()
    return wf


@pytest.mark.asyncio
async def test_break_mode_move_self_heals(mock_portal_extra):
    init_db()
    mock_app.BREAK_STATE["mode"] = "move"
    db = SessionLocal()
    try:
        wf = _reset_quick_submit(db)
        run = Run(workflow_id=wf.id, status="queued", credential_profile="demo", trigger="test")
        db.add(run)
        db.commit()
        db.refresh(run)

        fake = FakeLLMClient(
            [json.dumps({"selector": "#relocated-send-btn", "action": "click", "confidence": 0.94, "reason": "button moved into nested wrapper"})]
        )
        runner = WorkflowRunner(SessionLocal, llm_client=fake, pause_timeout_seconds=10)
        status = await runner.execute_run(run.id, {})
        db.refresh(run)
        assert status == "succeeded"
        assert run.healed_count >= 1
        assert run.llm_calls == 1
        mock_app.BREAK_STATE["mode"] = "normal"
    finally:
        db.close()


@pytest.mark.asyncio
async def test_human_takeover_manual_selector_persists(mock_portal_extra):
    init_db()
    mock_app.BREAK_STATE["mode"] = "rename"
    db = SessionLocal()
    try:
        wf = _reset_quick_submit(db)
        run = Run(workflow_id=wf.id, status="queued", credential_profile="demo", trigger="test")
        db.add(run)
        db.commit()
        db.refresh(run)

        # Force LLM to fail so circuit breaker trips cleanly -> paused
        failing_llm = FakeLLMClient(
            [
                json.dumps({"selector": "#nonexistent-a", "action": "click", "confidence": 0.2, "reason": "bad guess"}),
                json.dumps({"selector": "#nonexistent-b", "action": "click", "confidence": 0.2, "reason": "bad guess"}),
            ]
        )
        runner = WorkflowRunner(SessionLocal, llm_client=failing_llm, pause_timeout_seconds=15)
        pause_reg = {}
        task = asyncio.create_task(runner.execute_run(run.id, pause_reg))

        for _ in range(100):
            await asyncio.sleep(0.15)
            if run.id in pause_reg:
                break
        assert run.id in pause_reg

        # Operator supplies manual selector during takeover
        pause_reg[run.id].decision = "manual_selector"
        pause_reg[run.id].manual_selector = "#v2-final-confirm-x9"
        pause_reg[run.id].event.set()
        final_status = await task
        assert final_status == "succeeded"

        human_fix = (
            db.query(HealedSelector)
            .filter_by(source="human", new_selector="#v2-final-confirm-x9")
            .order_by(HealedSelector.id.desc())
            .first()
        )
        assert human_fix is not None
        mock_app.BREAK_STATE["mode"] = "normal"
    finally:
        db.close()


@pytest.mark.asyncio
async def test_human_takeover_abort(mock_portal_extra):
    init_db()
    mock_app.BREAK_STATE["mode"] = "remove"
    db = SessionLocal()
    try:
        wf = _reset_quick_submit(db)
        run = Run(workflow_id=wf.id, status="queued", credential_profile="demo", trigger="test")
        db.add(run)
        db.commit()
        db.refresh(run)

        failing_llm = FakeLLMClient(
            [
                json.dumps({"selector": "#nope1", "action": "click", "confidence": 0.1, "reason": "missing"}),
                json.dumps({"selector": "#nope2", "action": "click", "confidence": 0.1, "reason": "missing"}),
            ]
        )
        runner = WorkflowRunner(SessionLocal, llm_client=failing_llm, pause_timeout_seconds=15)
        pause_reg = {}
        task = asyncio.create_task(runner.execute_run(run.id, pause_reg))

        for _ in range(100):
            await asyncio.sleep(0.15)
            if run.id in pause_reg:
                break
        assert run.id in pause_reg

        pause_reg[run.id].decision = "abort"
        pause_reg[run.id].event.set()
        final_status = await task
        assert final_status == "aborted"
        mock_app.BREAK_STATE["mode"] = "normal"
    finally:
        db.close()


@pytest.mark.asyncio
async def test_storage_state_session_persistence(mock_portal_extra):
    init_db()
    mock_app.BREAK_STATE["mode"] = "normal"
    db = SessionLocal()
    try:
        wf = _reset_quick_submit(db)
        run = Run(workflow_id=wf.id, status="queued", credential_profile="demo_session", trigger="test")
        db.add(run)
        db.commit()
        db.refresh(run)

        runner = WorkflowRunner(SessionLocal, llm_client=FakeLLMClient([]), pause_timeout_seconds=10)
        status = await runner.execute_run(run.id, {}, use_storage_state=True)
        assert status == "succeeded"
        state_file = settings.STORAGE_STATES_DIR / "demo_session.json"
        assert state_file.exists()
        data = json.loads(state_file.read_text(encoding="utf-8"))
        assert "cookies" in data
        assert len(data["cookies"]) >= 1
    finally:
        db.close()


def test_profile_upload_json_and_csv():
    with TestClient(fastapi_app) as client:
        headers = {"X-API-Key": settings.API_KEY}

        # JSON upload
        j_payload = json.dumps({"full_name": "Rohan Shah", "email": "rohan@test.in", "city": "Vadodara"}).encode()
        r1 = client.post(
            "/profiles/upload",
            headers=headers,
            files={"file": ("vendor.json", io.BytesIO(j_payload), "application/json")},
            data={"name": "Upload JSON Test", "kind": "vendor", "use_llm": "false"},
        )
        assert r1.status_code == 201
        assert r1.json()["data"]["full_name"] == "Rohan Shah"
        client.delete(f"/profiles/{r1.json()['id']}", headers=headers)

        # CSV upload
        c_payload = b"full_name,email,city\nNeha Mehta,neha@test.in,Ahmedabad\n"
        r2 = client.post(
            "/profiles/upload",
            headers=headers,
            files={"file": ("vendor.csv", io.BytesIO(c_payload), "text/csv")},
            data={"name": "Upload CSV Test", "kind": "vendor", "use_llm": "false"},
        )
        assert r2.status_code == 201
        assert r2.json()["data"]["city"] == "Ahmedabad"
        client.delete(f"/profiles/{r2.json()['id']}", headers=headers)


@pytest.mark.asyncio
async def test_extension_content_js_updates_react_controlled_state(mock_portal_extra):
    content_js = (ROOT / "extension" / "content.js").read_text(encoding="utf-8")
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(f"{mock_portal_extra}/react-form", wait_until="domcontentloaded")
        await page.wait_for_selector("#rf-name", timeout=10000)

        # Load extension content.js directly into fresh page context (simulating world:"MAIN")
        await page.add_script_tag(content=content_js)
        scan = await page.evaluate("() => window.__MOKSH_SCAN_FIELDS__()")
        assert len(scan["fields"]) >= 9
        # Ensure password/hidden fields are never exposed
        assert all(f["type"] != "password" for f in scan["fields"])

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
            {"field_id": "rf-notes", "dom_id": "rf-notes", "value": "Enterprise MSP & AI partner."},
        ]
        results = await page.evaluate("async (items) => await window.__MOKSH_INJECT_FIELDS__(items)", items)
        assert all(r["ok"] for r in results), f"Some fields failed: {results}"

        # Assert React's ACTUAL component state JSON updated (not just visual DOM text!)
        state_text = await page.locator("#react-state-json").inner_text()
        state = json.loads(state_text)
        assert state["full_name"] == "Priya Patel"
        assert state["email"] == "priya.patel@acmecloud.in"
        assert state["category"] == "Cloud Services"
        assert state["department"] == "AI Engineering"
        assert state["start_date"] == "2026-12-20"
        assert state["notes"] == "Enterprise MSP & AI partner."

        await browser.close()
