from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import HealedSelector, Profile, Run, Site, Step, Workflow
from app.security import verify_api_key

router = APIRouter(prefix="/sites", tags=["Sites & Customers"], dependencies=[Depends(verify_api_key)])


class SiteCreate(BaseModel):
    name: str
    base_url: str
    customer: str = ""
    environment: str = "production"


@router.get("")
def list_sites(db: Session = Depends(get_db)):
    sites = db.query(Site).order_by(Site.id).all()
    wfs = db.query(Workflow).all()
    runs = db.query(Run).all()
    profiles = db.query(Profile).all()
    steps_map = {s.id: s for s in db.query(Step).all()}
    heals = db.query(HealedSelector).all()

    wf_site = {w.id: w.site_name for w in wfs}

    out = []
    for s in sites:
        s_wfs = [w for w in wfs if w.site_name == s.name]
        s_runs = [r for r in runs if wf_site.get(r.workflow_id) == s.name]
        s_profiles = [p for p in profiles if p.site_name == s.name]
        s_heals = [
            h for h in heals
            if steps_map.get(h.step_id) and wf_site.get(steps_map[h.step_id].workflow_id) == s.name
        ]
        out.append(
            {
                "id": s.id,
                "name": s.name,
                "base_url": s.base_url,
                "customer": s.customer,
                "environment": s.environment,
                "status": s.status,
                "workflow_count": len(s_wfs),
                "run_count": len(s_runs),
                "paused_count": sum(1 for r in s_runs if r.status == "paused"),
                "profile_count": len(s_profiles),
                "healed_count": len(s_heals),
            }
        )
    return out


@router.post("", status_code=201)
def create_site(payload: SiteCreate, db: Session = Depends(get_db)):
    if db.query(Site).filter_by(name=payload.name.strip()).first():
        raise HTTPException(409, "Site with that name already exists.")
    site = Site(
        name=payload.name.strip(),
        base_url=payload.base_url.strip(),
        customer=payload.customer.strip(),
        environment=payload.environment,
    )
    db.add(site)
    db.commit()
    db.refresh(site)
    return {
        "id": site.id,
        "name": site.name,
        "base_url": site.base_url,
        "customer": site.customer,
        "environment": site.environment,
    }
