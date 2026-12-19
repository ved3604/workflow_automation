from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AlertSetting, NotificationLog
from app.notifier import send_critical_alert
from app.security import encrypt_secret, verify_api_key

router = APIRouter(prefix="/alerts", tags=["Alerts & SMTP"], dependencies=[Depends(verify_api_key)])


class SmtpConfigUpdate(BaseModel):
    enabled: bool = False
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: Optional[str] = None  # leave blank to preserve existing saved password
    use_tls: bool = True
    from_email: str = ""
    to_email: str = ""


class TestAlertRequest(BaseModel):
    recipient: Optional[str] = None
    subject: str = "Test Critical Alert — ResilientAuto Control Plane"


@router.get("/smtp")
def get_smtp_config(db: Session = Depends(get_db)):
    cfg = db.query(AlertSetting).first()
    if not cfg:
        return {
            "enabled": False,
            "smtp_host": "smtp.gmail.com",
            "smtp_port": 587,
            "smtp_username": "",
            "has_password": False,
            "use_tls": True,
            "from_email": "",
            "to_email": "",
        }
    return {
        "enabled": cfg.enabled,
        "smtp_host": cfg.smtp_host,
        "smtp_port": cfg.smtp_port,
        "smtp_username": cfg.smtp_username,
        "has_password": bool(cfg.smtp_password_enc),
        "use_tls": cfg.use_tls,
        "from_email": cfg.from_email,
        "to_email": cfg.to_email,
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
    }


@router.put("/smtp")
def update_smtp_config(payload: SmtpConfigUpdate, db: Session = Depends(get_db)):
    cfg = db.query(AlertSetting).first()
    if not cfg:
        cfg = AlertSetting()
        db.add(cfg)
    cfg.enabled = payload.enabled
    cfg.smtp_host = payload.smtp_host.strip()
    cfg.smtp_port = payload.smtp_port
    cfg.smtp_username = payload.smtp_username.strip()
    if payload.smtp_password:
        cfg.smtp_password_enc = encrypt_secret(payload.smtp_password)
    cfg.use_tls = payload.use_tls
    cfg.from_email = payload.from_email.strip()
    cfg.to_email = payload.to_email.strip()
    cfg.updated_at = datetime.utcnow()
    db.commit()
    return {"status": "saved", "enabled": cfg.enabled, "has_password": bool(cfg.smtp_password_enc)}


@router.post("/test")
def trigger_test_alert(payload: TestAlertRequest, db: Session = Depends(get_db)):
    entry = send_critical_alert(
        db,
        subject=payload.subject,
        message=(
            "This is a test notification from ResilientAuto Super-Admin Control Plane.\n"
            "Critical incidents (website outages, circuit breaker pauses, unrecoverable step failures) "
            "will alert this address automatically."
        ),
        site_name="All Sites",
        severity="info",
        recipient_override=payload.recipient,
    )
    return {
        "id": entry.id,
        "delivery_status": entry.delivery_status,
        "recipient": entry.recipient,
        "error": entry.error,
    }


@router.get("/logs")
def list_alert_logs(limit: int = 50, db: Session = Depends(get_db)):
    rows = db.query(NotificationLog).order_by(NotificationLog.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "run_id": r.run_id,
            "site_name": r.site_name,
            "severity": r.severity,
            "subject": r.subject,
            "recipient": r.recipient,
            "message": r.message,
            "delivery_status": r.delivery_status,
            "error": r.error,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
