import asyncio
import logging
from typing import Dict, Optional

from app.config import settings
from app.engine.runner import PauseControl, WorkflowRunner
from app.llm.client import LLMClient, get_llm_client

logger = logging.getLogger(__name__)


class RunManager:
    """
    Coordinates concurrent isolated workflow runs using asyncio.Semaphore.
    Tracks active tasks and paused human-takeover events in memory.
    """

    def __init__(self, db_session_factory, max_concurrent: Optional[int] = None, llm_client: Optional[LLMClient] = None):
        self.db_session_factory = db_session_factory
        self.max_concurrent = max_concurrent or settings.MAX_CONCURRENT_RUNS
        self.semaphore = asyncio.Semaphore(self.max_concurrent)
        self.llm_client = llm_client or get_llm_client()
        self.pause_registry: Dict[int, PauseControl] = {}
        self.active_tasks: Dict[int, asyncio.Task] = {}

    async def _run_guarded(self, run_id: int, use_storage_state: bool = False) -> str:
        async with self.semaphore:
            runner = WorkflowRunner(self.db_session_factory, llm_client=self.llm_client)
            try:
                return await runner.execute_run(run_id, self.pause_registry, use_storage_state=use_storage_state)
            finally:
                self.active_tasks.pop(run_id, None)

    def start_run(self, run_id: int, use_storage_state: bool = False) -> asyncio.Task:
        task = asyncio.create_task(self._run_guarded(run_id, use_storage_state=use_storage_state))
        self.active_tasks[run_id] = task
        return task

    def resume_run(self, run_id: int, manual_selector: Optional[str] = None) -> bool:
        ctrl = self.pause_registry.get(run_id)
        if not ctrl:
            return False
        if manual_selector:
            ctrl.decision = "manual_selector"
            ctrl.manual_selector = manual_selector
        else:
            ctrl.decision = "resume"
        ctrl.event.set()
        return True

    def abort_run(self, run_id: int) -> bool:
        ctrl = self.pause_registry.get(run_id)
        if ctrl:
            ctrl.decision = "abort"
            ctrl.event.set()
            return True
        task = self.active_tasks.get(run_id)
        if task and not task.done():
            task.cancel()
            return True
        return False
