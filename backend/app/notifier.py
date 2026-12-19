import logging
import smtplib
from email.message import EmailMessage
from typing import Optional

from app.models import AlertSetting, NotificationLog
from app.security import decrypt_secret

logger = logging.getLogger(__name__)


def send_critical_alert(
    db,
    subject: str,
    message: str,
    site_name: str = "",
    run_id: Optional[int] = None,
    severity: str = "critical",
    recipient_override: Optional[str] = None,
) -> NotificationLog:
    """
    Sends an SMTP email alert when enabled & configured; ALWAYS persists an audit row
    to notification_logs so operators see critical incidents in the Control Plane.
    """
    cfg = db.query(AlertSetting).first()
    recipient = (recipient_override or (cfg.to_email if cfg else "") or "").strip()
    delivery_status = "logged_only"
    error_text = ""

    if cfg and cfg.enabled and cfg.smtp_host and recipient:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"[{severity.upper()}] {subject}"
            msg["From"] = cfg.from_email or cfg.smtp_username or "alerts@resilientauto.io"
            msg["To"] = recipient
            msg.set_content(message)

            with smtplib.SMTP(cfg.smtp_host, int(cfg.smtp_port or 587), timeout=10) as server:
                if cfg.use_tls:
                    server.starttls()
                if cfg.smtp_username and cfg.smtp_password_enc:
                    pw = decrypt_secret(cfg.smtp_password_enc)
                    server.login(cfg.smtp_username, pw)
                server.send_message(msg)
            delivery_status = "sent"
            logger.info("SMTP alert sent to %s: %s", recipient, subject)
        except Exception as exc:
            delivery_status = "failed"
            error_text = str(exc)[:300]
            logger.warning("SMTP alert delivery failed (%s): %s", recipient, error_text)

    entry = NotificationLog(
        run_id=run_id,
        site_name=site_name,
        severity=severity,
        subject=subject,
        recipient=recipient or "(unconfigured)",
        message=message,
        delivery_status=delivery_status,
        error=error_text,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry
