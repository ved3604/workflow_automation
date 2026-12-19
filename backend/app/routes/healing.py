from typing import Optional
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import HealedSelector, Step, Workflow
from app.security import verify_api_key

router = APIRouter(prefix="/healed-selectors", tags=["Healing History"], dependencies=[Depends(verify_api_key)])


@router.get("")
def list_healed_selectors(site_name: Optional[str] = None, db: Session = Depends(get_db)):
    rows = db.query(HealedSelector).order_by(HealedSelector.id.desc()).all()
    steps = {s.id: s for s in db.query(Step).all()}
    wfs_all = db.query(Workflow).all()
    wfs = {w.id: w.name for w in wfs_all}
    wf_sites = {w.id: (w.site_name or "Nexus Vendor Hub") for w in wfs_all}
    out = []
    for h in rows:
        st = steps.get(h.step_id)
        s_site = wf_sites.get(st.workflow_id, "Nexus Vendor Hub") if st else "Nexus Vendor Hub"
        if site_name and s_site != site_name:
            continue
        out.append(
            {
                "id": h.id,
                "step_id": h.step_id,
                "step_name": st.name if st else f"Step #{h.step_id}",
                "workflow_name": wfs.get(st.workflow_id, "") if st else "",
                "site_name": s_site,
                "old_selector": h.old_selector,
                "new_selector": h.new_selector,
                "source": h.source,
                "reason": h.reason,
                "model": h.model,
                "diff": h.diff or {},
                "success_count": h.success_count,
                "created_at": h.created_at.isoformat() if h.created_at else None,
            }
        )
    return out
