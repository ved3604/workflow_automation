import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from playwright.async_api import Browser, BrowserContext, Page, TimeoutError as PWTimeoutError, async_playwright
from sqlalchemy.orm import Session

from app.config import settings
from app.healing.dom_pruner import prune_page_dom
from app.healing.healer import ALLOWED_ACTIONS, is_unique_visible, run_healing_ladder
from app.llm.client import LLMClient, get_llm_client
from app.models import Artifact, Credential, HealedSelector, Run, RunStep, Step, Workflow
from app.notifier import send_critical_alert
from app.security import decrypt_secret, resolve_secrets_in_text

logger = logging.getLogger(__name__)


@dataclass
class StepResult:
    status: str  # passed | healed | failed | paused | aborted
    attempts: int = 1
    healed: bool = False
    heal_source: str = ""
    selector_used: str = ""
    error: str = ""
    duration_ms: int = 0
    output: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PauseControl:
    """Coordination handle for human-in-the-loop takeover on a paused run."""
    event: asyncio.Event = field(default_factory=asyncio.Event)
    decision: str = ""  # resume | manual_selector | abort
    manual_selector: str = ""


class WorkflowRunner:
    """
    Deterministic-first async Playwright engine.
    - Isolated BrowserContext per run (zero cookie/storage leakage).
    - Optional session storage_state reuse per credential_profile.
    - Resolves {{secret:name}} ONLY inside the runner, never sent to any LLM.
    - Escalates through Healing Ladder ONLY when a step fails.
    - Circuit breaker pauses run for manual human takeover via asyncio.Event.
    """

    def __init__(
        self,
        db_session_factory,
        llm_client: Optional[LLMClient] = None,
        pause_timeout_seconds: Optional[int] = None,
    ):
        self.db_session_factory = db_session_factory
        self.llm_client = llm_client or get_llm_client()
        self.pause_timeout_seconds = (
            pause_timeout_seconds
            if pause_timeout_seconds is not None
            else settings.PAUSE_TIMEOUT_SECONDS
        )

    def _storage_state_path(self, credential_profile: str) -> Path:
        safe = "".join(c for c in (credential_profile or "default") if c.isalnum() or c in "-_")
        return settings.STORAGE_STATES_DIR / f"{safe}.json"

    def _resolve_secret(self, db: Session, name: str) -> Optional[str]:
        cred = db.query(Credential).filter_by(name=name).first()
        if not cred:
            return None
        return decrypt_secret(cred.encrypted_value)

    async def _save_artifact(
        self,
        db: Session,
        run_id: int,
        run_step_id: int,
        artifact_type: str,
        filename: str,
        content: bytes | str,
        meta: Optional[Dict[str, Any]] = None,
    ) -> str:
        folder = settings.ARTIFACTS_DIR / str(run_id) / str(run_step_id)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / filename
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        rel_path = f"{run_id}/{run_step_id}/{filename}"
        db.add(
            Artifact(
                run_step_id=run_step_id,
                type=artifact_type,
                path=rel_path,
                meta=meta or {},
            )
        )
        db.commit()
        return rel_path

    async def _capture_failure_artifacts(
        self,
        db: Session,
        page: Page,
        run_id: int,
        run_step_id: int,
        error_msg: str,
        raw_html: str = "",
        pruned_json: str = "",
        dom_stats: Optional[Dict[str, Any]] = None,
        diff: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            shot = await page.screenshot(full_page=True)
            await self._save_artifact(db, run_id, run_step_id, "screenshot", "screenshot.png", shot)
        except Exception as exc:
            logger.warning("Could not capture screenshot: %s", exc)

        if not raw_html:
            try:
                raw_html = await page.content()
            except Exception:
                raw_html = ""
        if raw_html:
            await self._save_artifact(db, run_id, run_step_id, "raw_dom", "raw_dom.html", raw_html)

        if pruned_json:
            await self._save_artifact(
                db, run_id, run_step_id, "pruned_dom", "pruned_dom.json", pruned_json, meta=dom_stats or {}
            )

        if error_msg:
            await self._save_artifact(db, run_id, run_step_id, "error", "error.txt", error_msg)

        if diff:
            await self._save_artifact(
                db,
                run_id,
                run_step_id,
                "repair_diff",
                "repair_diff.json",
                json.dumps(diff, indent=2),
                meta=diff.get("dom_stats", {}),
            )

    async def _execute_action(
        self,
        page: Page,
        action: str,
        selector: str,
        value: str,
        params: Dict[str, Any],
        timeout_ms: int,
        run_id: int,
    ) -> Dict[str, Any]:
        output: Dict[str, Any] = {}
        if action == "goto":
            await page.goto(value, wait_until="domcontentloaded", timeout=max(timeout_ms, 10000))
            output["url"] = page.url
        elif action == "click":
            loc = page.locator(selector).first
            await loc.wait_for(state="visible", timeout=timeout_ms)
            await loc.click(timeout=timeout_ms)
            await page.wait_for_load_state("domcontentloaded", timeout=5000)
        elif action == "fill":
            loc = page.locator(selector).first
            await loc.wait_for(state="visible", timeout=timeout_ms)
            await loc.fill(value, timeout=timeout_ms)
        elif action == "select":
            loc = page.locator(selector).first
            await loc.wait_for(state="visible", timeout=timeout_ms)
            await loc.select_option(value, timeout=timeout_ms)
        elif action == "check":
            loc = page.locator(selector).first
            await loc.wait_for(state="visible", timeout=timeout_ms)
            await loc.check(timeout=timeout_ms)
        elif action == "upload":
            loc = page.locator(selector).first
            await loc.wait_for(state="attached", timeout=timeout_ms)
            await loc.set_input_files(value, timeout=timeout_ms)
            output["uploaded"] = Path(value).name
        elif action == "download":
            dl_dir = settings.DOWNLOADS_DIR / str(run_id)
            dl_dir.mkdir(parents=True, exist_ok=True)
            async with page.expect_download(timeout=timeout_ms) as dl_info:
                await page.locator(selector).first.click(timeout=timeout_ms)
            dl = await dl_info.value
            dest = dl_dir / dl.suggested_filename
            await dl.save_as(str(dest))
            output["download_file"] = dl.suggested_filename
            output["download_path"] = str(dest)
            output["download_bytes"] = dest.stat().st_size if dest.exists() else 0
        elif action == "wait_for":
            await page.locator(selector).first.wait_for(state="visible", timeout=timeout_ms)
        elif action == "assert_text":
            loc = page.locator(selector).first
            await loc.wait_for(state="visible", timeout=timeout_ms)
            actual = (await loc.inner_text(timeout=timeout_ms)).strip()
            if value and value.lower() not in actual.lower():
                raise AssertionError(f"Expected text containing '{value}', got '{actual[:160]}'")
            output["verified_text"] = actual[:160]
        elif action == "handle_dialog":
            # Dismisses an active modal/dialog if present; no-op otherwise
            loc = page.locator(selector).first
            if await loc.count() > 0 and await loc.is_visible():
                await loc.click(timeout=timeout_ms)
                output["dismissed"] = True
            else:
                output["dismissed"] = False
        elif action == "switch_frame":
            frame = page.frame_locator(selector)
            inp = params.get("input_selector")
            btn = params.get("click_selector")
            assert_sel = params.get("assert_selector")
            assert_txt = params.get("assert_text", "")
            if inp:
                await frame.locator(inp).fill(value, timeout=timeout_ms)
            if btn:
                await frame.locator(btn).click(timeout=timeout_ms)
            if assert_sel:
                await frame.locator(assert_sel).wait_for(state="visible", timeout=timeout_ms)
                actual = (await frame.locator(assert_sel).inner_text(timeout=timeout_ms)).strip()
                if assert_txt and assert_txt.lower() not in actual.lower():
                    raise AssertionError(f"Iframe expected '{assert_txt}', got '{actual[:120]}'")
                output["iframe_text"] = actual[:120]
        elif action == "extract_table":
            next_sel = params.get("next_selector")
            max_pages = int(params.get("max_pages", 5))
            all_rows: List[List[str]] = []
            pages_read = 0
            for _ in range(max_pages):
                await page.locator(selector).first.wait_for(state="visible", timeout=timeout_ms)
                rows = await page.evaluate(
                    """(sel) => {
                      const table = document.querySelector(sel);
                      if (!table) return [];
                      return Array.from(table.querySelectorAll('tbody tr')).map(
                        tr => Array.from(tr.querySelectorAll('td')).map(td => td.innerText.trim())
                      );
                    }""",
                    selector,
                )
                all_rows.extend(rows)
                pages_read += 1
                if not next_sel:
                    break
                nxt = page.locator(next_sel)
                if await nxt.count() == 0 or not await nxt.first.is_visible():
                    break
                await nxt.first.click(timeout=timeout_ms)
                await page.wait_for_load_state("domcontentloaded", timeout=5000)
            output["pages_read"] = pages_read
            output["rows_extracted"] = len(all_rows)
            output["sample_rows"] = all_rows[:3]
        else:
            raise ValueError(f"Unsupported workflow action: {action}")
        return output

    async def execute_run(
        self,
        run_id: int,
        pause_registry: Dict[int, PauseControl],
        use_storage_state: bool = False,
        browser: Optional[Browser] = None,
    ) -> str:
        db: Session = self.db_session_factory()
        own_pw = None
        own_browser: Optional[Browser] = None
        context: Optional[BrowserContext] = None
        final_status = "failed"

        try:
            run = db.query(Run).filter_by(id=run_id).first()
            if not run:
                return "failed"
            wf = db.query(Workflow).filter_by(id=run.workflow_id).first()
            if not wf:
                run.status = "failed"
                run.error_message = "Workflow not found."
                db.commit()
                return "failed"

            steps = db.query(Step).filter_by(workflow_id=wf.id).order_by(Step.order).all()
            run.status = "running"
            run.started_at = datetime.utcnow()
            db.commit()

            # Launch Playwright browser if not injected (caller/manager may share browser, ALWAYS fresh context!)
            if browser is None:
                own_pw = await async_playwright().start()
                own_browser = await own_pw.chromium.launch(headless=settings.HEADLESS)
                browser = own_browser

            # Fresh isolated BrowserContext per run — guarantees zero cookie/state bleed across runs!
            ctx_kwargs: Dict[str, Any] = {"accept_downloads": True}
            state_path = self._storage_state_path(run.credential_profile or wf.credential_profile)
            if use_storage_state and state_path.exists():
                ctx_kwargs["storage_state"] = str(state_path)

            context = await browser.new_context(**ctx_kwargs)
            page = await context.new_page()

            consecutive_failures = 0
            max_consecutive = settings.MAX_CONSECUTIVE_FAILURES
            max_heals_per_step = settings.MAX_HEAL_ATTEMPTS_PER_STEP

            for step in steps:
                t0 = time.perf_counter()
                run_step = RunStep(
                    run_id=run.id,
                    step_id=step.id,
                    step_order=step.order,
                    step_name=step.name,
                    action=step.action,
                    selector_used=step.selector,
                    status="running",
                    attempts=0,
                )
                db.add(run_step)
                db.commit()

                # Resolve {{secret:name}} placeholders strictly at runtime inside the runner
                try:
                    resolved_value = resolve_secrets_in_text(
                        step.value or "", lambda n: self._resolve_secret(db, n)
                    )
                except Exception as sec_exc:
                    run_step.status = "failed"
                    run_step.error = str(sec_exc)
                    run.status = "failed"
                    run.error_message = str(sec_exc)
                    run.ended_at = datetime.utcnow()
                    db.commit()
                    return "failed"

                # 1) Deterministic attempt (ZERO LLM calls!)
                current_selector = step.selector
                step_done = False
                last_error = ""
                healed = False
                heal_source = ""
                attempts = 0
                heal_attempts = 0

                while not step_done:
                    attempts += 1
                    run_step.attempts = attempts
                    run_step.selector_used = current_selector
                    try:
                        out = await self._execute_action(
                            page=page,
                            action=step.action,
                            selector=current_selector,
                            value=resolved_value,
                            params=step.params or {},
                            timeout_ms=settings.STEP_TIMEOUT_MS,
                            run_id=run.id,
                        )
                        if out.get("download_path"):
                            await self._save_artifact(
                                db,
                                run.id,
                                run_step.id,
                                "download",
                                out["download_file"],
                                Path(out["download_path"]).read_bytes(),
                                meta={"bytes": out.get("download_bytes", 0)},
                            )
                        run_step.output = out
                        run_step.status = "healed" if healed else "passed"
                        run_step.healed = healed
                        run_step.heal_source = heal_source
                        run_step.duration_ms = int((time.perf_counter() - t0) * 1000)
                        consecutive_failures = 0
                        db.commit()
                        step_done = True
                        break
                    except Exception as exc:
                        last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
                        logger.info("Run %d step %d (%s) failed attempt %d: %s", run.id, step.order, step.name, attempts, last_error)

                    # Only attempt self-healing on DOM-targeting actions
                    if step.action not in ("click", "fill", "select", "check", "assert_text", "wait_for"):
                        break

                    if heal_attempts >= max_heals_per_step:
                        break

                    heal_attempts += 1
                    heal = await run_healing_ladder(
                        page=page,
                        llm_client=self.llm_client,
                        old_selector=step.selector,
                        fallbacks=list(step.fallbacks or []),
                        action=step.action if step.action in ALLOWED_ACTIONS else "click",
                        intent=step.intent or step.name,
                        error_message=last_error,
                    )
                    if heal.llm_called:
                        run.llm_calls += 1
                        db.commit()

                    if heal.success:
                        if heal.is_modal_dismiss:
                            # Dismiss blocking modal, save artifact, and retry ORIGINAL step selector!
                            try:
                                await page.locator(heal.selector).first.click(timeout=3000)
                                await page.wait_for_timeout(200)
                                healed = True
                                heal_source = heal.source
                                await self._capture_failure_artifacts(
                                    db,
                                    page,
                                    run.id,
                                    run_step.id,
                                    error_msg=f"Modal dismissed via {heal.selector}: {last_error}",
                                    raw_html=heal.raw_html,
                                    pruned_json=heal.pruned_result.to_json_payload() if heal.pruned_result else "",
                                    dom_stats=heal.pruned_result.to_stats() if heal.pruned_result else {},
                                    diff=heal.diff,
                                )
                                run.healed_count += 1
                                db.commit()
                                continue
                            except Exception as mod_exc:
                                last_error = f"Modal dismiss failed: {mod_exc}"
                                continue

                        # Test the repaired selector; ONLY save to DB if retry actually succeeds!
                        old_sel = step.selector
                        try:
                            out = await self._execute_action(
                                page=page,
                                action=step.action,
                                selector=heal.selector,
                                value=resolved_value,
                                params=step.params or {},
                                timeout_ms=settings.STEP_TIMEOUT_MS,
                                run_id=run.id,
                            )
                            # Retried step succeeded -> PERSIST healed selector for zero-LLM future runs!
                            existing_fallbacks = list(step.fallbacks or [])
                            if old_sel and old_sel not in existing_fallbacks:
                                existing_fallbacks.append(old_sel)
                            step.selector = heal.selector
                            step.fallbacks = existing_fallbacks
                            step.version = (step.version or 1) + 1

                            db.add(
                                HealedSelector(
                                    step_id=step.id,
                                    old_selector=old_sel,
                                    new_selector=heal.selector,
                                    source=heal.source,
                                    reason=heal.reason,
                                    model=heal.model,
                                    diff=heal.diff,
                                    success_count=1,
                                )
                            )
                            run.healed_count += 1
                            run_step.output = out
                            run_step.selector_used = heal.selector
                            run_step.status = "healed"
                            run_step.healed = True
                            run_step.heal_source = heal.source
                            run_step.attempts = attempts + 1
                            run_step.duration_ms = int((time.perf_counter() - t0) * 1000)
                            db.commit()

                            await self._capture_failure_artifacts(
                                db,
                                page,
                                run.id,
                                run_step.id,
                                error_msg=f"Healed from '{old_sel}' -> '{heal.selector}' ({heal.source})",
                                raw_html=heal.raw_html,
                                pruned_json=heal.pruned_result.to_json_payload() if heal.pruned_result else "",
                                dom_stats=heal.pruned_result.to_stats() if heal.pruned_result else {},
                                diff=heal.diff,
                            )
                            consecutive_failures = 0
                            step_done = True
                            break
                        except Exception as retry_exc:
                            last_error = f"Healed selector '{heal.selector}' failed on retry: {retry_exc}"
                            await self._capture_failure_artifacts(
                                db,
                                page,
                                run.id,
                                run_step.id,
                                error_msg=last_error,
                                raw_html=heal.raw_html,
                                pruned_json=heal.pruned_result.to_json_payload() if heal.pruned_result else "",
                                dom_stats=heal.pruned_result.to_stats() if heal.pruned_result else {},
                                diff=heal.diff,
                            )
                    else:
                        last_error = f"{last_error} | Heal failed: {heal.error}"
                        await self._capture_failure_artifacts(
                            db,
                            page,
                            run.id,
                            run_step.id,
                            error_msg=last_error,
                            raw_html=heal.raw_html,
                            pruned_json=heal.pruned_result.to_json_payload() if heal.pruned_result else "",
                            dom_stats=heal.pruned_result.to_stats() if heal.pruned_result else {},
                            diff=heal.diff,
                        )

                if step_done:
                    continue

                # Step exhausted heal attempts -> Circuit Breaker trips & PAUSE for human takeover!
                consecutive_failures += 1
                run_step.status = "paused"
                run_step.error = last_error
                run_step.duration_ms = int((time.perf_counter() - t0) * 1000)
                run.status = "paused"
                run.paused_step_id = step.id
                run.error_message = (
                    f"Circuit breaker tripped on step {step.order} ({step.name}) "
                    f"after {heal_attempts} heal attempt(s) (consecutive_failures={consecutive_failures}/{max_consecutive})."
                )
                db.commit()
                try:
                    send_critical_alert(
                        db,
                        subject=f"Human Takeover Needed — {wf.name} (Run #{run.id})",
                        message=f"Site: {wf.site_name or 'Nexus Vendor Hub'}\nStep: {step.order}. {step.name}\nReason: {run.error_message}\nLast error: {last_error[:300]}",
                        site_name=wf.site_name or "Nexus Vendor Hub",
                        run_id=run.id,
                        severity="critical",
                    )
                except Exception:
                    pass

                # Capture fresh screenshot if not already saved
                if not db.query(Artifact).filter_by(run_step_id=run_step.id, type="screenshot").first():
                    try:
                        pruned, raw_html = await prune_page_dom(page, step.intent or step.name)
                        await self._capture_failure_artifacts(
                            db, page, run.id, run_step.id, last_error,
                            raw_html=raw_html, pruned_json=pruned.to_json_payload(), dom_stats=pruned.to_stats()
                        )
                    except Exception:
                        pass

                ctrl = PauseControl()
                pause_registry[run.id] = ctrl
                try:
                    await asyncio.wait_for(ctrl.event.wait(), timeout=self.pause_timeout_seconds)
                except asyncio.TimeoutError:
                    run_step.status = "aborted"
                    run.status = "aborted"
                    run.error_message = f"Paused run timed out after {self.pause_timeout_seconds}s waiting for human takeover."
                    run.ended_at = datetime.utcnow()
                    db.commit()
                    return "aborted"
                finally:
                    pause_registry.pop(run.id, None)

                if ctrl.decision == "abort":
                    run_step.status = "aborted"
                    run.status = "aborted"
                    run.error_message = "Aborted manually by operator."
                    run.ended_at = datetime.utcnow()
                    db.commit()
                    return "aborted"

                # Operator chose resume OR manual selector
                run.status = "running"
                run.paused_step_id = None
                db.commit()

                chosen_selector = ctrl.manual_selector.strip() if ctrl.decision == "manual_selector" else step.selector
                if ctrl.decision == "resume":
                    # Reload page so recovered UI / cleared outage is reflected before retry
                    try:
                        await page.reload(wait_until="domcontentloaded", timeout=10000)
                    except Exception:
                        pass
                try:
                    out = await self._execute_action(
                        page=page,
                        action=step.action,
                        selector=chosen_selector,
                        value=resolved_value,
                        params=step.params or {},
                        timeout_ms=settings.STEP_TIMEOUT_MS,
                        run_id=run.id,
                    )
                    if ctrl.decision == "manual_selector" and chosen_selector:
                        old_sel = step.selector
                        fb = list(step.fallbacks or [])
                        if old_sel and old_sel not in fb:
                            fb.append(old_sel)
                        step.selector = chosen_selector
                        step.fallbacks = fb
                        step.version = (step.version or 1) + 1
                        db.add(
                            HealedSelector(
                                step_id=step.id,
                                old_selector=old_sel,
                                new_selector=chosen_selector,
                                source="human",
                                reason="Manual selector supplied by operator during human takeover.",
                                model="human-operator",
                                diff={"old_selector": old_sel, "new_selector": chosen_selector, "source": "human"},
                                success_count=1,
                            )
                        )
                        run.healed_count += 1
                    run_step.status = "healed" if ctrl.decision == "manual_selector" else "passed"
                    run_step.healed = ctrl.decision == "manual_selector"
                    run_step.heal_source = "human" if ctrl.decision == "manual_selector" else ""
                    run_step.selector_used = chosen_selector
                    run_step.output = out
                    run_step.duration_ms = int((time.perf_counter() - t0) * 1000)
                    consecutive_failures = 0
                    db.commit()
                except Exception as human_exc:
                    run_step.status = "failed"
                    run_step.error = f"Human takeover retry failed: {human_exc}"
                    run.status = "failed"
                    run.error_message = run_step.error
                    run.ended_at = datetime.utcnow()
                    db.commit()
                    return "failed"

            # Save reusable session cookies/storage for credential profile
            if use_storage_state:
                try:
                    await context.storage_state(path=str(state_path))
                except Exception:
                    pass

            # Build concise run summary
            all_steps = db.query(RunStep).filter_by(run_id=run.id).all()
            run.status = "succeeded"
            run.ended_at = datetime.utcnow()
            run.summary = {
                "total_steps": len(all_steps),
                "passed": sum(1 for s in all_steps if s.status == "passed"),
                "healed": sum(1 for s in all_steps if s.status == "healed"),
                "llm_calls": run.llm_calls,
                "final_url": page.url,
            }
            db.commit()
            final_status = "succeeded"
            return final_status

        except Exception as exc:
            logger.exception("Unhandled error in run %d", run_id)
            run = db.query(Run).filter_by(id=run_id).first()
            if run:
                run.status = "failed"
                run.error_message = f"{type(exc).__name__}: {exc}"
                run.ended_at = datetime.utcnow()
                db.commit()
                try:
                    send_critical_alert(
                        db,
                        subject=f"Critical Workflow Failure — Run #{run.id}",
                        message=f"Unhandled error (possible site outage or browser crash): {run.error_message}",
                        severity="critical",
                        run_id=run.id,
                    )
                except Exception:
                    pass
            return "failed"
        finally:
            if context is not None:
                try:
                    await context.close()
                except Exception:
                    pass
            if own_browser is not None:
                try:
                    await own_browser.close()
                except Exception:
                    pass
            if own_pw is not None:
                try:
                    await own_pw.stop()
                except Exception:
                    pass
            db.close()
