from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Step, Workflow
from app.security import verify_api_key

router = APIRouter(prefix="/workflows", tags=["Workflows"], dependencies=[Depends(verify_api_key)])


class StepSchema(BaseModel):
    order: int
    name: str = ""
    action: str = Field(..., example="click")
    selector: str = Field(default="", example="#btn-submit-vendor")
    fallbacks: List[str] = Field(default_factory=list)
    intent: str = Field(default="", example="Submit vendor registration button")
    value: str = ""
    params: Dict[str, Any] = Field(default_factory=dict)


class WorkflowCreate(BaseModel):
    name: str = Field(..., example="Custom Login Check")
    site_name: str = "Nexus Vendor Hub"
    description: str = ""
    credential_profile: str = "demo"
    cron_expression: Optional[str] = None
    steps: List[StepSchema] = Field(default_factory=list)


class ScheduleUpdate(BaseModel):
    cron_expression: Optional[str] = Field(default=None, example="0 9 * * *")


@router.get("")
def list_workflows(site_name: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(Workflow)
    if site_name:
        q = q.filter(Workflow.site_name == site_name)
    wfs = q.order_by(Workflow.id).all()
    return [
        {
            "id": w.id,
            "name": w.name,
            "site_name": w.site_name or "Nexus Vendor Hub",
            "description": w.description,
            "credential_profile": w.credential_profile,
            "cron_expression": w.cron_expression,
            "step_count": len(w.steps),
            "steps": [
                {
                    "id": s.id,
                    "order": s.order,
                    "name": s.name,
                    "action": s.action,
                    "selector": s.selector,
                    "fallbacks": s.fallbacks,
                    "intent": s.intent,
                    "version": s.version,
                }
                for s in w.steps
            ],
        }
        for w in wfs
    ]


@router.post("", status_code=201)
def create_workflow(payload: WorkflowCreate, db: Session = Depends(get_db)):
    wf = Workflow(
        name=payload.name,
        site_name=payload.site_name,
        description=payload.description,
        credential_profile=payload.credential_profile,
        cron_expression=payload.cron_expression,
    )
    db.add(wf)
    db.flush()
    for st in payload.steps:
        db.add(Step(workflow_id=wf.id, **st.model_dump()))
    db.commit()
    db.refresh(wf)
    return {"id": wf.id, "name": wf.name}


@router.post("/{workflow_id}/schedule")
def update_schedule(
    workflow_id: int,
    payload: ScheduleUpdate,
    request: Request,
    db: Session = Depends(get_db),
):
    wf = db.query(Workflow).filter_by(id=workflow_id).first()
    if not wf:
        raise HTTPException(404, "Workflow not found.")
    wf.cron_expression = (payload.cron_expression or "").strip() or None
    db.commit()
    scheduler = getattr(request.app.state, "scheduler", None)
    if scheduler:
        scheduler.sync_workflow(wf.id, wf.cron_expression)
    return {"id": wf.id, "cron_expression": wf.cron_expression}


@router.post("/{workflow_id}/reset-selectors")
def reset_demo_selectors(workflow_id: int, db: Session = Depends(get_db)):
    """Helper for demos: restore original Step 3 submit selector so fault-injection can be replayed cleanly."""
    wf = db.query(Workflow).filter_by(id=workflow_id).first()
    if not wf:
        raise HTTPException(404, "Workflow not found.")
    reset_count = 0
    for s in wf.steps:
        if "Submit Vendor Registration" in (s.name or ""):
            s.selector = "#btn-submit-vendor"
            s.fallbacks = []
            s.version = 1
            reset_count += 1
    db.commit()
    return {"workflow_id": workflow_id, "reset_steps": reset_count}
