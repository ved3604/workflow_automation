"""
Automated 6-step fault-injection & self-healing proof script.
Runs against the live mock portal (port 5001) and REAL configured LLM (Groq/Gemini).
Prints concrete metrics (llm_calls, raw-vs-pruned DOM sizes, tokens, healed selectors)
and saves JSON report to data/demo_metrics.json for ARCHITECTURE.md.
"""
import asyncio
import importlib.util
import json
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx
from werkzeug.serving import make_server

_mock_spec = importlib.util.spec_from_file_location("mock_portal_app", ROOT / "mock-portal" / "app.py")
mock_app = importlib.util.module_from_spec(_mock_spec)
_mock_spec.loader.exec_module(mock_app)

from app.config import settings
from app.db import SessionLocal, init_db
from app.engine.runner import PauseControl, WorkflowRunner
from app.models import Artifact, HealedSelector, Run, Workflow


def ensure_mock_portal():
    try:
        r = httpx.get(f"{settings.MOCK_PORTAL_URL}/health", timeout=2.0)
        if r.status_code == 200:
            return None
    except Exception:
        pass
    server = make_server("127.0.0.1", 5001, mock_app.app)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    time.sleep(0.4)
    return server


def set_break_mode(mode: str):
    r = httpx.post(f"{settings.MOCK_PORTAL_URL}/admin/break?mode={mode}", timeout=5.0)
    r.raise_for_status()


def reset_portal():
    r = httpx.post(f"{settings.MOCK_PORTAL_URL}/admin/reset", timeout=5.0)
    r.raise_for_status()


def reset_submit_selector(db, wf_id: int):
    wf = db.query(Workflow).filter_by(id=wf_id).first()
    for s in wf.steps:
        if "Submit Vendor Registration" in (s.name or ""):
            s.selector = "#btn-submit-vendor"
            s.fallbacks = []
            s.version = 1
    db.commit()


async def main():
    print("=" * 72)
    print("  MOKSH TECH ASSIGNMENT 04 — LIVE FAULT-INJECTION DEMO PROOF")
    print(f"  LLM Provider: {settings.LLM_PROVIDER} ({settings.GROQ_MODEL}) | Fallback: {settings.LLM_FALLBACK}")
    print("=" * 72)

    server = ensure_mock_portal()
    init_db()
    db = SessionLocal()
    report = {"provider": settings.LLM_PROVIDER, "model": settings.GROQ_MODEL, "steps": []}

    try:
        wf_full = db.query(Workflow).filter_by(name="Vendor Onboarding E2E (Mock Portal)").first()
        wf_quick = db.query(Workflow).filter_by(name="Quick Fault-Injection Demo").first()
        runner = WorkflowRunner(SessionLocal, pause_timeout_seconds=15)

        def new_run(wf_id: int) -> Run:
            r = Run(workflow_id=wf_id, status="queued", credential_profile="demo", trigger="demo")
            db.add(r)
            db.commit()
            db.refresh(r)
            return r

        # Step 1: Normal full E2E run -> expect succeeded, llm_calls = 0
        print("\n[1/6] Clean Portal — Full 28-Step Vendor E2E Workflow...")
        reset_portal()
        reset_submit_selector(db, wf_full.id)
        r1 = new_run(wf_full.id)
        s1 = await runner.execute_run(r1.id, {})
        db.refresh(r1)
        ext = [rs for rs in r1.run_steps if rs.action == "extract_table"][0]
        print(f"      Status={s1} | llm_calls={r1.llm_calls} | healed={r1.healed_count} | rows_extracted={ext.output.get('rows_extracted')}")
        report["steps"].append({"step": 1, "name": "clean_e2e", "status": s1, "llm_calls": r1.llm_calls, "rows_extracted": ext.output.get("rows_extracted")})

        # Step 2: Break mode=rename -> expect LLM self-heal & persisted fix
        print("\n[2/6] BREAK MODE: rename — Expect Ladder -> LLM Repair -> Save Fix...")
        reset_submit_selector(db, wf_quick.id)
        set_break_mode("rename")
        r2 = new_run(wf_quick.id)
        s2 = await runner.execute_run(r2.id, {})
        db.refresh(r2)
        latest_heal = db.query(HealedSelector).order_by(HealedSelector.id.desc()).first()
        dom_stats = (latest_heal.diff or {}).get("dom_stats", {}) if latest_heal else {}
        tok_stats = (latest_heal.diff or {}).get("llm_tokens", {}) if latest_heal else {}
        print(f"      Status={s2} | llm_calls={r2.llm_calls} | healed={r2.healed_count}")
        if latest_heal:
            print(f"      Healed: {latest_heal.old_selector} -> {latest_heal.new_selector} (source={latest_heal.source}, model={latest_heal.model})")
            print(f"      DOM Prune: raw={dom_stats.get('raw_html_chars')} chars ({dom_stats.get('est_tokens_raw')} tok) -> pruned={dom_stats.get('pruned_chars')} chars ({dom_stats.get('est_tokens_pruned')} tok) | -{dom_stats.get('reduction_pct')}%")
            print(f"      LLM Tokens: {tok_stats}")
        report["steps"].append({
            "step": 2,
            "name": "break_rename_heal",
            "status": s2,
            "llm_calls": r2.llm_calls,
            "old_selector": latest_heal.old_selector if latest_heal else None,
            "new_selector": latest_heal.new_selector if latest_heal else None,
            "source": latest_heal.source if latest_heal else None,
            "model": latest_heal.model if latest_heal else None,
            "dom_stats": dom_stats,
            "llm_tokens": tok_stats,
        })

        # Step 3: Re-run STILL broken portal -> expect succeeded with llm_calls=0 (saved fix reused!)
        print("\n[3/6] STILL BROKEN (rename) — Re-run Expecting ZERO LLM Calls...")
        r3 = new_run(wf_quick.id)
        s3 = await runner.execute_run(r3.id, {})
        db.refresh(r3)
        print(f"      Status={s3} | llm_calls={r3.llm_calls} (saved fix reused deterministically!)")
        report["steps"].append({"step": 3, "name": "reuse_healed_zero_llm", "status": s3, "llm_calls": r3.llm_calls})

        # Step 4 & 5: Break mode=remove -> circuit breaker trips -> PAUSED -> human resume after reset!
        print("\n[4/6] BREAK MODE: remove — Expect Circuit Breaker -> PAUSED for Human Takeover...")
        reset_submit_selector(db, wf_quick.id)
        set_break_mode("remove")
        r4 = new_run(wf_quick.id)
        pause_reg = {}
        task = asyncio.create_task(runner.execute_run(r4.id, pause_reg))
        paused_ok = False
        for _ in range(120):
            await asyncio.sleep(0.25)
            if r4.id in pause_reg:
                paused_ok = True
                break
        db.refresh(r4)
        print(f"      Observed paused={paused_ok} | status={r4.status} | reason={r4.error_message}")
        report["steps"].append({"step": 4, "name": "break_remove_paused", "paused": paused_ok, "status": r4.status, "llm_calls": r4.llm_calls})

        print("\n[5/6] HUMAN TAKEOVER — Restoring portal & Resuming Paused Run...")
        reset_portal()
        if r4.id in pause_reg:
            pause_reg[r4.id].decision = "resume"
            pause_reg[r4.id].event.set()
        s4 = await task
        db.refresh(r4)
        print(f"      Resumed Final Status={s4} | llm_calls={r4.llm_calls}")
        report["steps"].append({"step": 5, "name": "human_takeover_resume", "final_status": s4})

        # Step 6: Break mode=modal -> unexpected overlay modal detected & dismissed!
        print("\n[6/6] BREAK MODE: modal — Unexpected Overlay Modal Handling...")
        reset_submit_selector(db, wf_quick.id)
        set_break_mode("modal")
        r6 = new_run(wf_quick.id)
        s6 = await runner.execute_run(r6.id, {})
        db.refresh(r6)
        print(f"      Status={s6} | llm_calls={r6.llm_calls} | healed={r6.healed_count}")
        report["steps"].append({"step": 6, "name": "break_modal_dismissed", "status": s6, "llm_calls": r6.llm_calls, "healed": r6.healed_count})

        reset_portal()
        reset_submit_selector(db, wf_quick.id)
        out_path = settings.DATA_DIR / "demo_metrics.json"
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print("\n" + "=" * 72)
        print(f"  DEMO COMPLETE! Real metrics saved to: {out_path}")
        print("=" * 72)
    finally:
        db.close()
        if server:
            server.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
