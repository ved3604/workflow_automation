import logging
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.db import SessionLocal
from app.models import Run, Workflow

logger = logging.getLogger(__name__)


class WorkflowScheduler:
    def __init__(self, run_manager):
        self.run_manager = run_manager
        self.scheduler = AsyncIOScheduler()

    def start(self) -> None:
        if not self.scheduler.running:
            self.scheduler.start()
        db = SessionLocal()
        try:
            for wf in db.query(Workflow).filter(Workflow.cron_expression.isnot(None)).all():
                self.sync_workflow(wf.id, wf.cron_expression)
        finally:
            db.close()

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    def sync_workflow(self, workflow_id: int, cron_expression: Optional[str]) -> None:
        job_id = f"wf_{workflow_id}"
        if self.scheduler.get_job(job_id):
            self.scheduler.remove_job(job_id)
        if not cron_expression:
            return
        try:
            trigger = CronTrigger.from_crontab(cron_expression)
            self.scheduler.add_job(
                self._trigger_scheduled_run,
                trigger=trigger,
                id=job_id,
                args=[workflow_id],
                replace_existing=True,
            )
            logger.info("Scheduled workflow %d with cron '%s'", workflow_id, cron_expression)
        except Exception as exc:
            logger.warning("Invalid cron '%s' for workflow %d: %s", cron_expression, workflow_id, exc)

    async def _trigger_scheduled_run(self, workflow_id: int) -> None:
        db = SessionLocal()
        try:
            wf = db.query(Workflow).filter_by(id=workflow_id).first()
            if not wf:
                return
            run = Run(
                workflow_id=wf.id,
                status="queued",
                credential_profile=wf.credential_profile,
                trigger="cron",
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            self.run_manager.start_run(run.id)
        finally:
            db.close()
