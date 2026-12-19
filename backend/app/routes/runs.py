import json
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import Artifact, Run, RunStep, Workflow
from app.security import verify_api_key

router = APIRouter(prefix="/runs", tags=["Runs"], dependencies=[Depends(verify_api_key)])


class TriggerRunRequest(BaseModel):
    workflow_id: int = Field(..., example=1)
    credential_profile: Optional[str] = None
    use_storage_state: bool = False
    trigger: str = "manual"


class ResumeRunRequest(BaseModel):
    manual_selector: Optional[str] = Field(default=None, example="#v2-final-confirm-x9")


def _serialize_artifact(art: Artifact) -> dict:
    full_path = settings.ARTIFACTS_DIR / art.path
    text_preview = ""
    if art.type in ("error", "repair_diff", "pruned_dom") and full_path.exists():
        try:
            text_preview = full_path.read_text(encoding="utf-8", errors="replace")[:4000]
        except Exception:
            text_preview = ""
    return {
        "id": art.id,
        "type": art.type,
        "path": art.path,
        "url": f"/artifacts/{art.path}",
        "meta": art.meta or {},
        "preview": text_preview,
    }


@router.get("")
def list_runs(limit: int = 40, site_name: Optional[str] = None, db: Session = Depends(get_db)):
    wf_all = db.query(Workflow).all()
    wf_map = {w.id: w.name for w in wf_all}
    wf_site = {w.id: (w.site_name or "Nexus Vendor Hub") for w in wf_all}
    runs = db.query(Run).order_by(Run.id.desc()).limit(limit).all()
    if site_name:
        runs = [r for r in runs if wf_site.get(r.workflow_id) == site_name]
    return [
        {
            "id": r.id,
            "workflow_id": r.workflow_id,
            "workflow_name": wf_map.get(r.workflow_id, f"Workflow #{r.workflow_id}"),
            "site_name": wf_site.get(r.workflow_id, "Nexus Vendor Hub"),
            "status": r.status,
            "llm_calls": r.llm_calls,
            "healed_count": r.healed_count,
            "trigger": r.trigger,
            "error_message": r.error_message,
            "paused_step_id": r.paused_step_id,
            "summary": r.summary or {},
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "ended_at": r.ended_at.isoformat() if r.ended_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in runs
    ]


@router.post("", status_code=202)
async def trigger_run(payload: TriggerRunRequest, request: Request, db: Session = Depends(get_db)):
    wf = db.query(Workflow).filter_by(id=payload.workflow_id).first()
    if not wf:
        raise HTTPException(404, "Workflow not found.")
    run = Run(
        workflow_id=wf.id,
        status="queued",
        credential_profile=payload.credential_profile or wf.credential_profile,
        trigger=payload.trigger,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    manager = request.app.state.run_manager
    manager.start_run(run.id, use_storage_state=payload.use_storage_state)
    return {"id": run.id, "status": run.status, "workflow_id": wf.id}


@router.get("/{run_id}")
def get_run_detail(run_id: int, db: Session = Depends(get_db)):
    r = db.query(Run).filter_by(id=run_id).first()
    if not r:
        raise HTTPException(404, "Run not found.")
    wf = db.query(Workflow).filter_by(id=r.workflow_id).first()
    return {
        "id": r.id,
        "workflow_id": r.workflow_id,
        "workflow_name": wf.name if wf else f"Workflow #{r.workflow_id}",
        "status": r.status,
        "credential_profile": r.credential_profile,
        "llm_calls": r.llm_calls,
        "healed_count": r.healed_count,
        "trigger": r.trigger,
        "summary": r.summary or {},
        "error_message": r.error_message,
        "paused_step_id": r.paused_step_id,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "ended_at": r.ended_at.isoformat() if r.ended_at else None,
        "steps": [
            {
                "id": rs.id,
                "step_id": rs.step_id,
                "step_order": rs.step_order,
                "step_name": rs.step_name,
                "action": rs.action,
                "selector_used": rs.selector_used,
                "status": rs.status,
                "attempts": rs.attempts,
                "healed": rs.healed,
                "heal_source": rs.heal_source,
                "error": rs.error,
                "output": rs.output or {},
                "duration_ms": rs.duration_ms,
                "artifacts": [_serialize_artifact(a) for a in rs.artifacts],
            }
            for rs in r.run_steps
        ],
    }


@router.post("/{run_id}/resume")
def resume_run(run_id: int, payload: ResumeRunRequest, request: Request, db: Session = Depends(get_db)):
    r = db.query(Run).filter_by(id=run_id).first()
    if not r:
        raise HTTPException(404, "Run not found.")
    manager = request.app.state.run_manager
    ok = manager.resume_run(run_id, manual_selector=payload.manual_selector)
    if not ok:
        raise HTTPException(409, f"Run {run_id} is not currently paused in memory (status={r.status}).")
    return {
        "id": run_id,
        "action": "manual_selector" if payload.manual_selector else "resume",
        "manual_selector": payload.manual_selector,
    }


@router.post("/{run_id}/abort")
def abort_run(run_id: int, request: Request, db: Session = Depends(get_db)):
    r = db.query(Run).filter_by(id=run_id).first()
    if not r:
        raise HTTPException(404, "Run not found.")
    manager = request.app.state.run_manager
    ok = manager.abort_run(run_id)
    if not ok and r.status in ("queued", "paused"):
        r.status = "aborted"
        r.error_message = "Aborted via API."
        db.commit()
        return {"id": run_id, "status": "aborted"}
    return {"id": run_id, "signal_sent": ok}
