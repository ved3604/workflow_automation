import asyncio
import importlib.util
import json
import sys
import threading
import time
from pathlib import Path

import pytest
from werkzeug.serving import make_server

_mock_spec = importlib.util.spec_from_file_location(
    "mock_portal_app", Path(__file__).resolve().parents[1] / "mock-portal" / "app.py"
)
mock_app = importlib.util.module_from_spec(_mock_spec)
_mock_spec.loader.exec_module(mock_app)

from app.config import settings
from app.db import SessionLocal, init_db
from app.engine.runner import PauseControl, WorkflowRunner
from app.llm.client import FakeLLMClient
from app.models import HealedSelector, Run, Step, Workflow


@pytest.fixture(scope="module")
def mock_portal_server():
    server = make_server("127.0.0.1", 5001, mock_app.app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.3)
    yield "http://127.0.0.1:5001"
    server.shutdown()


@pytest.mark.asyncio
async def test_e2e_zero_llm_then_heal_then_reuse(mock_portal_server):
    init_db()
    mock_app.BREAK_STATE["mode"] = "normal"

    db = SessionLocal()
    try:
        wf = db.query(Workflow).filter_by(name="Vendor Onboarding E2E (Mock Portal)").first()
        assert wf is not None
        # Reset submit selector for deterministic clean start
        for s in wf.steps:
            if "Submit Vendor Registration" in s.name:
                s.selector = "#btn-submit-vendor"
                s.fallbacks = []
                s.version = 1
        db.commit()

        # 1) Full E2E run on normal portal -> ZERO LLM calls!
        run1 = Run(workflow_id=wf.id, status="queued", credential_profile="demo", trigger="test")
        db.add(run1)
        db.commit()
        db.refresh(run1)

        fake_llm = FakeLLMClient([])
        runner = WorkflowRunner(SessionLocal, llm_client=fake_llm, pause_timeout_seconds=10)
        status1 = await runner.execute_run(run1.id, {})
        db.refresh(run1)
        assert status1 == "succeeded"
        assert run1.llm_calls == 0
        assert len(fake_llm.calls) == 0

        # Check paginated extraction actually read all 5 pages (25 rows)
        ext_step = [s for s in run1.run_steps if s.action == "extract_table"][0]
        assert ext_step.output["rows_extracted"] == 25
        assert ext_step.output["pages_read"] == 5

        # 2) Break portal with mode=rename -> Quick workflow heals via LLM & saves fix!
        mock_app.BREAK_STATE["mode"] = "rename"
        wf2 = db.query(Workflow).filter_by(name="Quick Fault-Injection Demo").first()
        for s in wf2.steps:
            if "Submit Vendor Registration" in s.name:
                s.selector = "#btn-submit-vendor"
                s.fallbacks = []
                s.version = 1
        db.commit()

        run2 = Run(workflow_id=wf2.id, status="queued", credential_profile="demo", trigger="test")
        db.add(run2)
        db.commit()
        db.refresh(run2)

        heal_llm = FakeLLMClient(
            [json.dumps({"selector": "#v2-final-confirm-x9", "action": "click", "confidence": 0.96, "reason": "button id renamed in UI v2"})]
        )
        runner2 = WorkflowRunner(SessionLocal, llm_client=heal_llm, pause_timeout_seconds=10)
        status2 = await runner2.execute_run(run2.id, {})
        db.refresh(run2)
        assert status2 == "succeeded"
        assert run2.healed_count >= 1
        assert run2.llm_calls == 1

        # 3) Re-run STILL broken portal -> ZERO LLM calls because fix was saved!
        run3 = Run(workflow_id=wf2.id, status="queued", credential_profile="demo", trigger="test")
        db.add(run3)
        db.commit()
        db.refresh(run3)

        zero_llm = FakeLLMClient([])
        runner3 = WorkflowRunner(SessionLocal, llm_client=zero_llm, pause_timeout_seconds=10)
        status3 = await runner3.execute_run(run3.id, {})
        db.refresh(run3)
        assert status3 == "succeeded"
        assert run3.llm_calls == 0

        # Reset portal state
        mock_app.BREAK_STATE["mode"] = "normal"
    finally:
        db.close()


@pytest.mark.asyncio
async def test_concurrent_runs_isolate_cookies(mock_portal_server):
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)

        async def login_and_check(user, password):
            ctx = await browser.new_context()
            page = await ctx.new_page()
            await page.goto(f"{mock_portal_server}/login")
            await page.fill("#username", user)
            await page.fill("#password", password)
            await page.click("#btn-login")
            await page.wait_for_url("**/dashboard")
            await asyncio.sleep(0.3)
            resp = await page.evaluate("async () => (await fetch('/api/whoami')).json()")
            await ctx.close()
            return resp["user"]

        u1, u2 = await asyncio.gather(
            login_and_check("demo", "demo123"),
            login_and_check("alice", "alice123"),
        )
        await browser.close()
        assert u1 == "demo"
        assert u2 == "alice"
