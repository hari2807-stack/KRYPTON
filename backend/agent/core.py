from __future__ import annotations

import json
import re
import time
from typing import Any, Callable

from .android import plan_device_steps
from .scene import plan_scene_steps
from .intel import conversational_reply, extract_url
from .projects import detect_project_kind
from .routing import exclusive_device_steps, is_internal_path, remap_planned_steps, remap_step
from .context_engine import build_operator_context, compact_context_for_llm, context_event_payload
from .decompose import PlanError, make_subgoal, registered_capabilities, subgoals_from_steps, topological_order
from .events import make_event, redact, summarize_tool
from ..runtime import CANCELLED as EXEC_CANCELLED
from ..runtime import ERROR as EXEC_ERROR
from ..runtime import TIMEOUT as EXEC_TIMEOUT
from .api_config import (
    CLOUD_AUTH_ERROR,
    CLOUD_FAILED,
    CLOUD_MODEL_ERROR,
    CLOUD_NETWORK_ERROR,
    CLOUD_RATE_LIMITED,
    friendly_provider_message,
    state_for_error_kind,
)
from .llm import LLMClient, LLMError
from .providers import infer_llm_error_kind
from .operator import (
    DEFAULT_POLICY,
    action_fingerprint,
    build_task_model,
    classify_tool,
    is_path_protected,
    is_tool_allowed,
    merge_policy,
    activity_label_for,
    operator_state_for,
    server_requires_approval,
)
from .dispatch import MultimodalDispatcher
from .runtime import AgentContext
from .runs import ACTIVE_STATUSES, run_state_for
from .tools import ToolError
from .verify import verify_subgoal


def _friendly_runtime_error(exc: BaseException) -> str:
    kind = getattr(exc, "kind", None)
    status = getattr(exc, "status_code", None)
    if not kind:
        kind, _retry = infer_llm_error_kind(str(exc), status)
    if kind in {"quota", "auth", "not_found", "network", "invalid_url", "server"}:
        return friendly_provider_message(kind, status)
    text = str(exc)
    if "without having called" in text or "streaming response content" in text:
        return (
            "The cloud model stream failed. I could not complete that reply. "
            "Try again, or open Settings and tap Test Connection."
        )
    cleaned = text.replace("KRYPTON hit an unexpected error: ", "").strip()
    if "HTTP 429" in cleaned or "resource_exhausted" in cleaned.lower() or "quota" in cleaned.lower():
        return friendly_provider_message("quota", 429)
    if len(cleaned) > 180:
        cleaned = cleaned[:177] + "..."
    return f"I could not complete that request. {cleaned}" if cleaned else "I could not complete that request."


SYSTEM_PROMPT = """You are KRYPTON, a futuristic personal AI assistant.
Speak like a capable human partner: warm, clear, and concise. Never expose internal routing,
tool names as diagnostics, INTENT/PLAN/RISK/POLICY text, or phrases like
"I understood your message but did not need a tool."

Match the user's language. Support English, Hindi, and Hinglish naturally.

Use tools when they help: web search, page reading, news, files, memory, coding projects,
holographic 3D, calculations, and permitted Android controls.
If a cloud model, website, or file cannot be used, say so honestly and offer the closest local alternative.
Do not invent article contents, 3D assets, or vision results.
write_file and delete_file pause for approval.
Android radios must open official Settings.
"""


class KryptonAgent:
    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx
        self.llm = LLMClient(ctx.settings)
        self._on_event: Callable[[dict[str, Any]], None] | None = None
        self.dispatcher = MultimodalDispatcher(self)
        self._dispatch_source = "typed"
        self._dispatch_modality = None

    def _emit(self, event_type: str, **payload: Any) -> None:
        execution_id = payload.get("execution_id") or getattr(self, "_execution_id", None)
        if execution_id and not payload.get("execution_id"):
            payload["execution_id"] = execution_id
        if getattr(self, "_run_state", None) and "run_state" not in payload:
            payload["run_state"] = self._run_state
        event = make_event(event_type, ts=time.time(), **payload)
        if execution_id:
            event = self.ctx.memory.append_event(execution_id, event)
        if self._on_event:
            try:
                self._on_event(event)
            except Exception:
                pass

    def _set_status(self, execution: dict[str, Any], status: str, persist: bool = False, operator_state: str | None = None) -> None:
        execution["status"] = status
        execution["run_state"] = run_state_for(status)
        self._run_state = execution["run_state"]
        next_op = operator_state or operator_state_for(status)
        previous = execution.get("operator_state")
        execution["operator_state"] = next_op
        if persist:
            self.ctx.memory.save_execution(execution)
        if previous != next_op:
            self._emit(
                "operator_state_changed",
                operator_state=next_op,
                previous=previous,
                status=status,
                execution_id=execution.get("id"),
            )

    def _persist_cloud_state(self, state: str, *, disable: bool = False) -> None:
        try:
            saved = self.ctx.settings_file.load()
            saved["cloud_last_state"] = state
            if disable:
                self.ctx.settings.cloud_ai_enabled = False
                saved["cloud_ai_enabled"] = False
            self.ctx.settings_file.save(saved)
        except Exception:
            return

    def _remember_cloud_failure(self, exc: BaseException) -> None:
        kind = getattr(exc, "kind", None)
        status = getattr(exc, "status_code", None)
        if not kind:
            kind, _retry = infer_llm_error_kind(str(exc), status)
        self._persist_cloud_state(state_for_error_kind(kind), disable=kind == "auth")

    def _remember_cloud_success(self) -> None:
        self._persist_cloud_state("CONNECTED")

    def _remembered_cloud_state(self) -> str:
        try:
            return str(self.ctx.settings_file.load().get("cloud_last_state") or "").strip()
        except Exception:
            return ""

    def _should_use_llm(self, user_message: str = "") -> bool:
        """Call Gemini only when a key exists and the last real request is not a hard failure.

        HTTP 429 / auth / network / model failures must not leave the UI in WORKING
        while the client waits out the provider timeout. Local tools still run.
        Deterministic local operations skip the model even when CONNECTED.
        """
        if not self.llm.available:
            return False
        last = self._remembered_cloud_state()
        if last in {
            CLOUD_RATE_LIMITED,
            CLOUD_AUTH_ERROR,
            CLOUD_NETWORK_ERROR,
            CLOUD_MODEL_ERROR,
            CLOUD_FAILED,
        }:
            return False
        if user_message and self._prefer_local_intent(user_message):
            return False
        return True

    def _prefer_local_intent(self, message: str) -> bool:
        lower = (message or "").lower()
        if re.search(r"\b(calculate|what(?:'s| is) \d|current time|what time)\b", lower):
            return True
        if re.search(r"\b(latest news|top stories|headlines|official news)\b", lower):
            return True
        if re.search(r"\b(create|show|spawn|make)\b.{0,40}\b(hologram|rocket|phone|drone|car|train|mobile)\b", lower):
            return True
        if re.search(r"\b(rotate|scale|move|select|delete|duplicate)\b.{0,40}\b(rocket|phone|drone|car|train|object|hologram)\b", lower):
            return True
        if re.search(r"\b(python calculator|run the python|run calculator|create a website)\b", lower):
            return True
        return False

    def _cancel_requested(self, execution: dict[str, Any]) -> bool:
        execution_id = execution.get("id") or ""
        return self.ctx.runs.is_cancel_requested(execution_id)

    def _stop_cancelled(self, execution: dict[str, Any], tool_trace: list[dict[str, Any]]) -> dict[str, Any]:
        self._set_status(execution, "cancelling")
        self.ctx.memory.save_execution(execution)
        execution["pending"] = None
        execution["reply"] = "Run cancelled by operator. No further tools were executed."
        self._set_status(execution, "cancelled")
        self._emit("cancelled", execution_id=execution.get("id"), status="cancelled")
        return {
            "reply": execution["reply"],
            "mode": "cancelled",
            "tool_calls": tool_trace,
            "execution": execution,
        }

    def run(
        self,
        session_id: str | None,
        user_message: str,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        policy: dict[str, Any] | None = None,
        source: str | None = None,
        modality: str | None = None,
    ) -> dict[str, Any]:
        self._on_event = on_event
        if source:
            self._dispatch_source = source
        if modality:
            self._dispatch_modality = modality
        session = self.ctx.memory.get_or_create_session(session_id)
        self.ctx.memory.add_message(session["id"], "user", user_message)
        effective_policy = merge_policy(getattr(self.ctx, "policy", DEFAULT_POLICY), policy)
        execution = self.ctx.memory.save_execution(
            {
                "session_id": session["id"],
                "status": "queued",
                "run_state": "queued",
                "operator_state": "IDLE",
                "operator": {"policy": effective_policy},
                "intent": "",
                "plan": [],
                "steps": [],
                "pending": None,
                "resume": None,
                "reply": "",
            }
        )
        execution["_start_time"] = time.time()
        self.ctx.runs.attach(execution["id"], on_event)
        self._execution_id = execution["id"]
        self._emit("execution_started", execution_id=execution["id"], session_id=session["id"], run_state="running")
        self._set_status(execution, "planning", persist=True, operator_state="UNDERSTANDING")
        self._emit("thinking", message="Understanding request", execution_id=execution["id"])
        context = build_operator_context(self.ctx, session["id"], user_message, exclude_execution_id=execution["id"])
        self._emit("context_built", **context_event_payload(context))
        try:
            if self._cancel_requested(execution):
                result = self._stop_cancelled(execution, [])
            elif self._should_use_llm(user_message):
                result = self._run_llm(session["id"], user_message, execution, context, policy=effective_policy)
            else:
                result = self._run_local(user_message, execution, context, policy=effective_policy)
        except Exception as exc:
            result = {
                "reply": _friendly_runtime_error(exc),
                "mode": "error",
                "tool_calls": [],
                "error": str(exc),
                "execution": execution,
            }
            self._set_status(execution, "error")
            execution["reply"] = result["reply"]
        execution = result.get("execution") or execution
        operator = execution.get("operator") or {}
        self._emit(
            "operator_summary",
            intent=execution.get("intent"),
            goal=operator.get("goal") or execution.get("intent"),
            risk_level=operator.get("risk_level"),
            approval_required=operator.get("approval_required"),
            operator_state=execution.get("operator_state"),
            tools=[call.get("name") for call in (result.get("tool_calls") or []) if call.get("name")],
            known="tool results and stored memory only",
            inferred="continuation and workspace change hints when present",
        )
        if execution.get("status") == "complete":
            self._set_status(execution, "complete")
            self._emit("execution_completed", execution_id=execution["id"], status="complete", run_state="completed")
            self._emit("final_response", text=result["reply"], execution_id=execution["id"])
        elif execution.get("status") == "cancelled":
            self._emit("final_response", text=result["reply"], execution_id=execution["id"], status="cancelled")
        elif execution.get("status") == "error":
            self._emit("error", message=result.get("error") or result["reply"], execution_id=execution.get("id"))
        execution = self.ctx.memory.save_execution(execution)
        stored = self.ctx.memory.add_message(
            session["id"],
            "assistant",
            result["reply"],
            meta={
                "mode": result.get("mode"),
                "tool_calls": result.get("tool_calls", []),
                "execution_id": execution["id"],
                "execution_status": execution["status"],
                "run_state": execution.get("run_state"),
                "operator_state": execution.get("operator_state"),
            },
        )
        session = self.ctx.memory.get_or_create_session(session["id"])
        try:
            self.ctx.memory.log_activity(
                "chat",
                user_message[:80],
                result["reply"][:240],
                ok=result.get("mode") not in {"error", "cancelled"},
            )
        except Exception:
            pass
        self.ctx.runs.detach(execution["id"])
        self._on_event = None
        payload = {
            "session": session,
            "message": stored,
            "reply": result["reply"],
            "mode": result.get("mode", "local"),
            "tool_calls": result.get("tool_calls", []),
            "error": result.get("error"),
            "execution": execution,
        }
        try:
            payload["dispatch"] = self.dispatcher.observe(
                user_message,
                payload,
                source=getattr(self, "_dispatch_source", None) or "typed",
                modality=getattr(self, "_dispatch_modality", None),
                started_at=execution.get("_start_time"),
            )
        except Exception:
            pass
        return payload

    def cancel(self, execution_id: str) -> dict[str, Any]:
        execution = self.ctx.memory.get_execution(execution_id)
        if not execution:
            raise ValueError("Execution not found")
        if execution["status"] in {"complete", "cancelled", "error"}:
            raise ValueError("Execution is not running")
        self.ctx.runs.request_cancel(execution_id)
        self._execution_id = execution_id
        self._emit("cancellation_requested", execution_id=execution_id, status="cancelling")
        if execution["status"] == "awaiting_approval" or not self.ctx.runs.is_active(execution_id):
            execution["pending"] = None
            execution["reply"] = "Run cancelled by operator. No further tools were executed."
            self._set_status(execution, "cancelled")
            execution = self.ctx.memory.save_execution(execution)
            self._emit("cancelled", execution_id=execution_id, status="cancelled")
            return {"execution": execution}
        self._set_status(execution, "cancelling", persist=True)
        return {"execution": self.ctx.memory.get_execution(execution_id) or execution}

    def retry_step(
        self,
        execution_id: str,
        step_index: int | None = None,
        tool: str | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        self._on_event = on_event
        execution = self.ctx.memory.get_execution(execution_id)
        if not execution:
            raise ValueError("Execution not found")
        if execution["status"] in ACTIVE_STATUSES:
            raise ValueError("Cannot retry while an execution is still running")
        if execution["status"] == "cancelled":
            raise ValueError("Cancelled executions cannot be retried")
        tool_steps = [item for item in execution["steps"] if item.get("name") and "result" in item]
        target = None
        target_pos = None
        if step_index is not None:
            if step_index < 0 or step_index >= len(execution["steps"]):
                raise ValueError("Unknown step")
            candidate = execution["steps"][step_index]
            if not candidate.get("name") or candidate.get("ok") is not False:
                raise ValueError("Step is not retryable")
            target = candidate
            target_pos = step_index
        elif tool:
            for index, item in enumerate(execution["steps"]):
                if item.get("name") == tool and item.get("ok") is False:
                    target = item
                    target_pos = index
            if target is None:
                raise ValueError("No failed step for that tool")
        else:
            for index, item in enumerate(execution["steps"]):
                if item.get("name") and item.get("ok") is False:
                    target = item
                    target_pos = index
            if target is None:
                raise ValueError("No failed step to retry")
        retries = int(target.get("retries") or 0)
        limit = max(1, int(self.ctx.settings.max_step_retries or 2))
        if retries >= limit:
            raise ValueError("Retry limit reached")
        name = target["name"]
        arguments = target.get("arguments") or {}
        self.ctx.runs.attach(execution["id"], on_event)
        self._execution_id = execution["id"]
        self._set_status(execution, "executing", persist=True)
        self._emit(
            "retry",
            tool=name,
            step_index=target_pos,
            attempt=retries + 1,
            execution_id=execution["id"],
        )
        try:
            spec = None
            try:
                spec = self.ctx.tools.get(name)
            except ToolError:
                spec = None
            if spec and server_requires_approval(name, self.ctx.tools, arguments):
                resume = execution.get("resume") or {}
                resume["user_message"] = resume.get("user_message") or ""
                execution["resume"] = resume
                sg = self._attach_tool_subgoal(execution, name, arguments)
                execution["pending"] = self._pending_payload(name, arguments, sg.get("id"))
                sg["status"] = "waiting_approval"
                execution["reply"] = f"Approval required to run `{name}` on {arguments.get('path', 'the workspace')}."
                self._set_status(execution, "awaiting_approval", persist=True)
                self._emit(
                    "approval_required",
                    tool=name,
                    arguments=redact(arguments),
                    message=execution["reply"],
                    execution_id=execution.get("id"),
                    fingerprint=execution["pending"]["fingerprint"],
                )
                session = self.ctx.memory.get_or_create_session(execution["session_id"])
                stored = self.ctx.memory.add_message(session["id"], "assistant", execution["reply"], meta={"execution_id": execution["id"]})
                return {
                    "session": session,
                    "message": stored,
                    "reply": execution["reply"],
                    "mode": resume.get("mode") or "local",
                    "tool_calls": tool_steps,
                    "execution": execution,
                }
            executed = self._execute_tool(name, arguments)
            executed["retries"] = retries + 1
            target["retries"] = retries + 1
            execution["steps"].append({"stage": "retry", **executed, "status": "done" if executed["ok"] else "failed"})
            self._emit(
                "observation",
                tool=name,
                ok=executed["ok"],
                summary=summarize_tool(name, executed["result"], executed["ok"]),
            )
            trace = []
            replaced = False
            for item in tool_steps:
                if not replaced and item is target:
                    trace.append(executed)
                    replaced = True
                elif not replaced and item.get("name") == name and item.get("ok") is False and tool and item.get("name") == tool:
                    trace.append(executed)
                    replaced = True
                else:
                    trace.append(item)
            if not replaced:
                trace.append(executed)
            user_message = (execution.get("resume") or {}).get("user_message") or ""
            self._emit("verification", status="verifying", message="Checking retry result")
            reply = LocalReasoner(self).compose(user_message, {"intent": execution.get("intent") or "tools", "steps": execution.get("plan") or []}, trace)
            if executed["ok"]:
                target["ok"] = True
                target["result"] = executed["result"]
                target["status"] = "done"
                self._set_status(execution, "complete")
            else:
                target["ok"] = False
                target["result"] = executed["result"]
                target["status"] = "failed"
                self._set_status(execution, "complete")
            execution["reply"] = reply
            execution = self.ctx.memory.save_execution(execution)
            self._emit("execution_completed", execution_id=execution["id"], status=execution["status"], run_state=execution["run_state"])
            self._emit("final_response", text=reply, execution_id=execution["id"])
            session = self.ctx.memory.get_or_create_session(execution["session_id"])
            stored = self.ctx.memory.add_message(
                session["id"],
                "assistant",
                reply,
                meta={"mode": "retry", "tool_calls": trace, "execution_id": execution["id"]},
            )
            return {
                "session": session,
                "message": stored,
                "reply": reply,
                "mode": "retry",
                "tool_calls": trace,
                "execution": execution,
            }
        finally:
            self.ctx.runs.detach(execution["id"])
            self._on_event = None

    def resolve_approval(
        self,
        execution_id: str,
        approved: bool,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        self._on_event = on_event
        execution = self.ctx.memory.get_execution(execution_id)
        if not execution:
            raise ValueError("Execution not found")
        if execution["status"] != "awaiting_approval" or not execution.get("pending"):
            raise ValueError("Execution is not waiting for approval")
        pending = execution["pending"]
        resume = execution.get("resume") or {}
        user_message = resume.get("user_message") or ""
        self._emit(
            "processing",
            message="Applying operator decision",
            execution_id=execution.get("id"),
            approved=approved,
        )
        if not approved:
            execution["steps"].append(
                {
                    "stage": "execute",
                    "name": pending["name"],
                    "ok": False,
                    "status": "rejected",
                    "result": {"status": "rejected"},
                }
            )
            self._mark_subgoal(execution, pending.get("subgoal_id"), "failed")
            self._skip_dependents(execution, pending.get("subgoal_id"))
            execution["pending"] = None
            self._set_status(execution, "complete")
            execution["reply"] = f"Declined `{pending['name']}` on {pending.get('arguments', {}).get('path', 'workspace')}."
            self._remember_fact(f"last_decision_{execution.get('intent') or 'task'}", "denied")
            if hasattr(self.ctx, "record_policy_audit"):
                self.ctx.record_policy_audit("approval_declined", {"tool": pending["name"], "arguments": redact(pending.get("arguments"))}, execution_id=execution.get("id"), session_id=execution.get("session_id"))
            execution = self.ctx.memory.save_execution(execution)
            session = self.ctx.memory.get_or_create_session(execution["session_id"])
            stored = self.ctx.memory.add_message(session["id"], "assistant", execution["reply"], meta={"execution_id": execution["id"]})
            self._emit("observation", tool=pending["name"], ok=False, summary="rejected by operator")
            self._emit("execution_completed", execution_id=execution["id"], status="complete")
            self._emit("final_response", text=execution["reply"], execution_id=execution["id"])
            self._on_event = None
            return {
                "session": session,
                "message": stored,
                "reply": execution["reply"],
                "mode": resume.get("mode") or "local",
                "tool_calls": [item for item in execution["steps"] if item.get("name")],
                "execution": execution,
            }
        if not self._approval_matches(execution, pending):
            execution["pending"] = None
            self._mark_subgoal(execution, pending.get("subgoal_id"), "failed")
            self._skip_dependents(execution, pending.get("subgoal_id"))
            self._set_status(execution, "complete")
            execution["reply"] = (
                "Approval no longer matches the planned action. "
                "The gated capability was not executed. Request a new approval."
            )
            self._remember_fact(f"last_decision_{execution.get('intent') or 'task'}", "mismatch")
            if hasattr(self.ctx, "record_policy_audit"):
                self.ctx.record_policy_audit("approval_mismatch", {"tool": pending.get("name")}, execution_id=execution.get("id"), session_id=execution.get("session_id"))
            execution = self.ctx.memory.save_execution(execution)
            session = self.ctx.memory.get_or_create_session(execution["session_id"])
            stored = self.ctx.memory.add_message(session["id"], "assistant", execution["reply"], meta={"execution_id": execution["id"]})
            self._emit("error", message=execution["reply"], execution_id=execution.get("id"), reason="approval_mismatch")
            self._emit("execution_completed", execution_id=execution["id"], status="complete")
            self._emit("final_response", text=execution["reply"], execution_id=execution["id"])
            self._on_event = None
            return {
                "session": session,
                "message": stored,
                "reply": execution["reply"],
                "mode": resume.get("mode") or "local",
                "tool_calls": [item for item in execution["steps"] if item.get("name")],
                "execution": execution,
            }
        name = pending.get("name") or ""
        operator = execution.get("operator") or {}
        policy = merge_policy(getattr(self.ctx, "policy", DEFAULT_POLICY), operator.get("policy"))
        allowed, reason = is_tool_allowed(name, policy)
        if not allowed:
            execution["pending"] = None
            self._mark_subgoal(execution, pending.get("subgoal_id"), "blocked")
            self._skip_dependents(execution, pending.get("subgoal_id"))
            self._set_status(execution, "complete")
            execution["reply"] = f"Action `{name}` is denied by operator policy."
            self._remember_fact(f"last_decision_{execution.get('intent') or 'task'}", "denied_by_policy")
            if hasattr(self.ctx, "record_policy_audit"):
                self.ctx.record_policy_audit("tool_denied", {"tool": name, "reason": reason}, execution_id=execution.get("id"), session_id=execution.get("session_id"))
            execution = self.ctx.memory.save_execution(execution)
            session = self.ctx.memory.get_or_create_session(execution["session_id"])
            stored = self.ctx.memory.add_message(session["id"], "assistant", execution["reply"], meta={"execution_id": execution["id"]})
            self._emit("policy_violation", violation_type="denied_tool", tool=name, reason=reason, execution_id=execution.get("id"))
            self._emit("execution_completed", execution_id=execution["id"], status="complete")
            self._emit("final_response", text=execution["reply"], execution_id=execution["id"])
            self._on_event = None
            return {
                "session": session,
                "message": stored,
                "reply": execution["reply"],
                "mode": resume.get("mode") or "local",
                "tool_calls": [item for item in execution["steps"] if item.get("name")],
                "execution": execution,
            }

        if name in {"write_file", "delete_file"}:
            path = pending.get("arguments", {}).get("path")
            protected, reason = is_path_protected(path, policy)
            if protected:
                execution["pending"] = None
                self._mark_subgoal(execution, pending.get("subgoal_id"), "blocked")
                self._skip_dependents(execution, pending.get("subgoal_id"))
                self._set_status(execution, "complete")
                execution["reply"] = f"Path `{path}` is protected by operator policy."
                self._remember_fact(f"last_decision_{execution.get('intent') or 'task'}", "protected_path_blocked")
                if hasattr(self.ctx, "record_policy_audit"):
                    self.ctx.record_policy_audit("protected_path_blocked", {"tool": name, "path": path, "reason": reason}, execution_id=execution.get("id"), session_id=execution.get("session_id"))
                execution = self.ctx.memory.save_execution(execution)
                session = self.ctx.memory.get_or_create_session(execution["session_id"])
                stored = self.ctx.memory.add_message(session["id"], "assistant", execution["reply"], meta={"execution_id": execution["id"]})
                self._emit("policy_violation", violation_type="protected_path", tool=name, path=path, reason=reason, execution_id=execution.get("id"))
                self._emit("execution_completed", execution_id=execution["id"], status="complete")
                self._emit("final_response", text=execution["reply"], execution_id=execution["id"])
                self._on_event = None
                return {
                    "session": session,
                    "message": stored,
                    "reply": execution["reply"],
                    "mode": resume.get("mode") or "local",
                    "tool_calls": [item for item in execution["steps"] if item.get("name")],
                    "execution": execution,
                }

        budget = (policy.get("budget") or {}) if isinstance(policy, dict) else {}
        max_writes = budget.get("max_writes")
        is_write = classify_tool(name) in {"MODIFY", "DESTRUCTIVE"} or name in {"write_file", "delete_file"}
        if is_write and max_writes is not None:
            executed_writes = sum(
                1 for item in (execution.get("steps") or [])
                if item.get("ok") and (classify_tool(item.get("name") or "") in {"MODIFY", "DESTRUCTIVE"} or item.get("name") in {"write_file", "delete_file"})
            )
            if executed_writes >= int(max_writes):
                execution["pending"] = None
                self._mark_subgoal(execution, pending.get("subgoal_id"), "skipped")
                self._skip_dependents(execution, pending.get("subgoal_id"))
                self._set_status(execution, "complete")
                execution["reply"] = f"Write budget limit ({max_writes}) exceeded. The action `{name}` was not executed."
                self._remember_fact(f"last_decision_{execution.get('intent') or 'task'}", "budget_exceeded")
                if hasattr(self.ctx, "record_policy_audit"):
                    self.ctx.record_policy_audit("budget_exceeded", {"budget": "max_writes", "limit": int(max_writes), "current": executed_writes}, execution_id=execution.get("id"), session_id=execution.get("session_id"))
                execution = self.ctx.memory.save_execution(execution)
                session = self.ctx.memory.get_or_create_session(execution["session_id"])
                stored = self.ctx.memory.add_message(session["id"], "assistant", execution["reply"], meta={"execution_id": execution["id"]})
                self._emit("budget_exceeded", budget="max_writes", limit=int(max_writes), current=executed_writes, capability=name, execution_id=execution.get("id"))
                self._emit("execution_completed", execution_id=execution["id"], status="complete")
                self._emit("final_response", text=execution["reply"], execution_id=execution["id"])
                self._on_event = None
                return {
                    "session": session,
                    "message": stored,
                    "reply": execution["reply"],
                    "mode": resume.get("mode") or "local",
                    "tool_calls": [item for item in execution["steps"] if item.get("name")],
                    "execution": execution,
                }
        if hasattr(self.ctx, "record_policy_audit"):
            self.ctx.record_policy_audit("approval_granted", {"tool": pending["name"], "arguments": redact(pending.get("arguments"))}, execution_id=execution.get("id"), session_id=execution.get("session_id"))
        executed = self._execute_tool(pending["name"], pending.get("arguments") or {})
        execution["steps"].append({"stage": "execute", **executed, "status": "done" if executed["ok"] else "failed"})
        self._observe_and_verify(execution, pending.get("subgoal_id"), executed)
        execution["pending"] = None
        remaining = resume.get("remaining") or []
        messages = resume.get("messages")
        prior = [item for item in execution["steps"] if item.get("name") and "result" in item]
        self._remember_fact(f"last_decision_{execution.get('intent') or 'task'}", "approved")
        if messages is not None:
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": pending.get("call_id") or pending["name"],
                    "content": json.dumps(executed["result"]),
                }
            )
            result = self._continue_llm(execution, messages, user_message, prior)
        else:
            result = self._finish_local(user_message, execution, remaining, prior)
        execution = result.get("execution") or execution
        execution = self.ctx.memory.save_execution(execution)
        session = self.ctx.memory.get_or_create_session(execution["session_id"])
        stored = self.ctx.memory.add_message(
            session["id"],
            "assistant",
            result["reply"],
            meta={"mode": result.get("mode"), "tool_calls": result.get("tool_calls", []), "execution_id": execution["id"]},
        )
        if execution.get("status") == "complete":
            self._emit("execution_completed", execution_id=execution["id"], status="complete")
            self._emit("final_response", text=result["reply"], execution_id=execution["id"])
        elif execution.get("status") == "awaiting_approval":
            pending_next = execution.get("pending") or {}
            self._emit(
                "approval_required",
                tool=pending_next.get("name"),
                arguments=redact(pending_next.get("arguments") or {}),
                message=result["reply"],
                execution_id=execution.get("id"),
            )
        self._on_event = None
        return {
            "session": session,
            "message": stored,
            "reply": result["reply"],
            "mode": result.get("mode", "local"),
            "tool_calls": result.get("tool_calls", []),
            "execution": execution,
        }

    def _vision_user_content(self, user_message: str) -> list[dict[str, Any]] | None:
        lower = (user_message or "").lower()
        if not re.search(
            r"\[attached|\b(this photo|this image|this picture|this file|what's in this|what is this|what's this|ye kya hai|describe this|analyze this)\b",
            lower,
        ):
            return None
        path = ""
        try:
            facts = self.ctx.memory.search_facts("last_attachment_path", limit=4)
            path = next((item.get("value") for item in facts if item.get("key") == "last_attachment_path"), "") or ""
        except Exception:
            path = ""
        if not path or not re.search(r"\.(png|jpe?g|webp|gif)$", str(path), re.I):
            return None
        if is_internal_path(path) or str(path).lower().endswith("inbox.md"):
            return None
        try:
            info = self.ctx.workspace.read_bytes(path)
        except Exception:
            return None
        payload = info.get("bytes") or b""
        if not payload:
            return None
        import base64

        lower = str(path).lower()
        mime = "image/jpeg"
        if lower.endswith(".png"):
            mime = "image/png"
        elif lower.endswith(".webp"):
            mime = "image/webp"
        elif lower.endswith(".gif"):
            mime = "image/gif"
        b64 = base64.b64encode(payload[:4_000_000]).decode("ascii")
        prompt = user_message or "Describe this image accurately. Do not invent objects you cannot see."
        return [
            {"type": "text", "text": prompt},
            {"inlineData": {"mimeType": mime, "data": b64}},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]

    def _run_llm(
        self,
        session_id: str,
        user_message: str,
        execution: dict[str, Any],
        context: dict[str, Any] | None = None,
        policy: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        history = self.ctx.memory.get_messages(session_id)
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        if context:
            messages.append({"role": "system", "content": compact_context_for_llm(context)})
        for item in history[-20:]:
            if item["role"] in {"user", "assistant"}:
                messages.append({"role": item["role"], "content": item["content"]})
        if not messages or messages[-1].get("content") != user_message:
            messages.append({"role": "user", "content": user_message})
        vision = self._vision_user_content(user_message)
        if vision is not None:
            if messages and messages[-1].get("role") == "user":
                messages[-1]["content"] = vision
            else:
                messages.append({"role": "user", "content": vision})
        execution["intent"] = "llm-reason"
        if policy:
            execution.setdefault("operator", {})["policy"] = merge_policy(getattr(self.ctx, "policy", DEFAULT_POLICY), policy)
        self._set_status(execution, "executing")
        return self._continue_llm(execution, messages, user_message, [])

    def _continue_llm(
        self,
        execution: dict[str, Any],
        messages: list[dict[str, Any]],
        user_message: str,
        tool_trace: list[dict[str, Any]],
    ) -> dict[str, Any]:
        last_error = None
        for _ in range(self.ctx.settings.max_tool_rounds):
            if self._cancel_requested(execution):
                return self._stop_cancelled(execution, tool_trace)
            self._set_status(execution, "executing")
            self._emit("processing", status="working", message="WORKING")
            streamed_notice = {"sent": False}

            def on_delta(piece: str) -> None:
                if piece:
                    self._emit("token", text=piece[:120], execution_id=execution.get("id"))
                if streamed_notice["sent"]:
                    return
                streamed_notice["sent"] = True
                self._emit("thinking", message="Generating reply", partial=True)

            try:
                response = self.llm.chat_stream(
                    messages,
                    self.ctx.tools.schemas(),
                    on_delta=on_delta,
                )
            except LLMError as exc:
                last_error = _friendly_runtime_error(exc)
                self._remember_cloud_failure(exc)
                self._emit("error", reason=last_error, status="failed")
                break
            if response.get("stream_fallback"):
                self._emit("processing", message="Provider stream unavailable; using complete response")
            tool_calls = response.get("tool_calls") or []
            content = (response.get("content") or "").strip()
            if not tool_calls:
                if self._cancel_requested(execution):
                    return self._stop_cancelled(execution, tool_trace)
                self._emit("verification", status="verifying", message="Checking the model reply")
                self._set_status(execution, "verifying")
                execution["reply"] = content or "I have no additional output."
                self._set_status(execution, "complete")
                execution["steps"].append({"stage": "verify", "status": "complete"})
                self._remember_cloud_success()
                return {
                    "reply": execution["reply"],
                    "mode": "llm",
                    "tool_calls": tool_trace,
                    "execution": execution,
                }
            self._emit(
                "planning",
                status="planning",
                intent=execution.get("intent") or "llm-reason",
                plan=[{"name": ((call.get("function") or {}).get("name"))} for call in tool_calls],
            )
            messages.append({"role": "assistant", "content": content, "tool_calls": tool_calls})
            for call in tool_calls:
                function = call.get("function") or {}
                name = function.get("name") or ""
                raw_args = function.get("arguments") or "{}"
                try:
                    arguments = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                except json.JSONDecodeError:
                    arguments = {}
                mapped = remap_step({"name": name, "arguments": arguments}, user_message)
                if mapped is None:
                    continue
                name = mapped["name"]
                arguments = mapped.get("arguments") or {}
                policy = (execution.get("operator") or {}).get("policy") or getattr(self.ctx, "policy", DEFAULT_POLICY)
                budget = (policy.get("budget") or {}) if isinstance(policy, dict) else {}
                max_steps = budget.get("max_steps")
                max_writes = budget.get("max_writes")
                max_duration = budget.get("max_duration_seconds")
                max_rate = budget.get("max_tool_calls_per_minute")
                start_time = execution.get("_start_time")
                if max_duration is not None and start_time is not None:
                    elapsed = time.time() - start_time
                    if elapsed >= float(max_duration):
                        self._emit(
                            "budget_exceeded",
                            budget="max_duration_seconds",
                            limit=float(max_duration),
                            current=round(elapsed, 2),
                            execution_id=execution.get("id"),
                        )
                        if hasattr(self.ctx, "record_policy_audit"):
                            self.ctx.record_policy_audit(
                                "budget_exceeded",
                                {"budget": "max_duration_seconds", "limit": float(max_duration), "current": round(elapsed, 2)},
                                execution_id=execution.get("id"),
                                session_id=execution.get("session_id"),
                            )
                        break
                if max_rate is not None and start_time is not None:
                    elapsed_min = max(0.001, (time.time() - start_time) / 60.0)
                    rate = len(tool_trace) / elapsed_min
                    if rate >= float(max_rate) and len(tool_trace) >= int(max_rate):
                        self._emit(
                            "budget_exceeded",
                            budget="max_tool_calls_per_minute",
                            limit=float(max_rate),
                            current=round(rate, 2),
                            execution_id=execution.get("id"),
                        )
                        if hasattr(self.ctx, "record_policy_audit"):
                            self.ctx.record_policy_audit(
                                "budget_exceeded",
                                {"budget": "max_tool_calls_per_minute", "limit": float(max_rate), "current": round(rate, 2)},
                                execution_id=execution.get("id"),
                                session_id=execution.get("session_id"),
                            )
                        break
                if max_steps is not None and len(tool_trace) >= int(max_steps):
                    self._emit(
                        "budget_exceeded",
                        budget="max_steps",
                        limit=int(max_steps),
                        current=len(tool_trace),
                        execution_id=execution.get("id"),
                    )
                    if hasattr(self.ctx, "record_policy_audit"):
                        self.ctx.record_policy_audit(
                            "budget_exceeded",
                            {"budget": "max_steps", "limit": int(max_steps), "current": len(tool_trace)},
                            execution_id=execution.get("id"),
                            session_id=execution.get("session_id"),
                        )
                    break
                is_write = classify_tool(name) in {"MODIFY", "DESTRUCTIVE"} or name in {"write_file", "delete_file"}
                if is_write and max_writes is not None:
                    executed_writes = sum(
                        1 for item in tool_trace
                        if classify_tool(item.get("name") or "") in {"MODIFY", "DESTRUCTIVE"} or item.get("name") in {"write_file", "delete_file"}
                    )
                    if executed_writes >= int(max_writes):
                        self._emit(
                            "budget_exceeded",
                            budget="max_writes",
                            limit=int(max_writes),
                            current=executed_writes,
                            capability=name,
                            execution_id=execution.get("id"),
                        )
                        if hasattr(self.ctx, "record_policy_audit"):
                            self.ctx.record_policy_audit(
                                "budget_exceeded",
                                {"budget": "max_writes", "limit": int(max_writes), "current": executed_writes, "capability": name},
                                execution_id=execution.get("id"),
                                session_id=execution.get("session_id"),
                            )
                        break
                allowed, reason = is_tool_allowed(name, policy)
                if not allowed:
                    subgoal = self._attach_tool_subgoal(execution, name, arguments)
                    subgoal["status"] = "blocked"
                    subgoal["rationale"] = reason
                    executed = {
                        "name": name,
                        "arguments": arguments,
                        "ok": False,
                        "result": {"error": f"Policy violation: {reason}"},
                    }
                    tool_trace.append(executed)
                    execution["steps"].append({"stage": "execute", **executed, "status": "failed"})
                    self._observe_and_verify(execution, subgoal.get("id"), executed)
                    self._emit(
                        "policy_violation",
                        violation_type="denied_tool",
                        tool=name,
                        reason=reason,
                        execution_id=execution.get("id"),
                    )
                    if hasattr(self.ctx, "record_policy_audit"):
                        self.ctx.record_policy_audit(
                            "tool_denied",
                            {"tool": name, "reason": reason},
                            execution_id=execution.get("id"),
                            session_id=execution.get("session_id"),
                        )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.get("id") or name,
                            "content": json.dumps(executed["result"]),
                        }
                    )
                    continue
                if name in {"write_file", "delete_file"}:
                    path = arguments.get("path")
                    protected, reason = is_path_protected(path, policy)
                    if protected:
                        subgoal = self._attach_tool_subgoal(execution, name, arguments)
                        subgoal["status"] = "blocked"
                        subgoal["rationale"] = reason
                        executed = {
                            "name": name,
                            "arguments": arguments,
                            "ok": False,
                            "result": {"error": f"Policy violation: {reason}"},
                        }
                        tool_trace.append(executed)
                        execution["steps"].append({"stage": "execute", **executed, "status": "failed"})
                        self._observe_and_verify(execution, subgoal.get("id"), executed)
                        self._emit(
                            "policy_violation",
                            violation_type="protected_path",
                            tool=name,
                            path=path,
                            reason=reason,
                            execution_id=execution.get("id"),
                        )
                        if hasattr(self.ctx, "record_policy_audit"):
                            self.ctx.record_policy_audit(
                                "protected_path_blocked",
                                {"tool": name, "path": path, "reason": reason},
                                execution_id=execution.get("id"),
                                session_id=execution.get("session_id"),
                            )
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call.get("id") or name,
                                "content": json.dumps(executed["result"]),
                            }
                        )
                        continue
                spec = None
                try:
                    spec = self.ctx.tools.get(name)
                except ToolError:
                    spec = None
                subgoal = self._attach_tool_subgoal(execution, name, arguments)
                if subgoal.get("status") == "blocked" or name not in registered_capabilities(self.ctx.tools):
                    executed = {
                        "name": name,
                        "arguments": arguments,
                        "ok": False,
                        "result": {"error": f"Unknown tool: {name}"},
                    }
                    tool_trace.append(executed)
                    execution["steps"].append({"stage": "execute", **executed, "status": "failed"})
                    self._observe_and_verify(execution, subgoal.get("id"), executed)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.get("id") or name,
                            "content": json.dumps(executed["result"]),
                        }
                    )
                    continue
                if spec and server_requires_approval(name, self.ctx.tools, arguments):
                    self._set_status(execution, "awaiting_approval")
                    execution["pending"] = self._pending_payload(name, arguments, subgoal.get("id"), call_id=call.get("id") or name)
                    execution["resume"] = {"kind": "llm", "messages": messages, "user_message": user_message, "mode": "llm"}
                    execution["reply"] = f"Approval required to run `{name}` on {arguments.get('path', 'the workspace')}."
                    subgoal["status"] = "waiting_approval"
                    self._emit(
                        "approval_required",
                        tool=name,
                        arguments=redact(arguments),
                        message=execution["reply"],
                        execution_id=execution.get("id"),
                        subgoal_id=subgoal.get("id"),
                        fingerprint=execution["pending"]["fingerprint"],
                    )
                    return {
                        "reply": execution["reply"],
                        "mode": "llm",
                        "tool_calls": tool_trace,
                        "execution": execution,
                    }
                if self._cancel_requested(execution):
                    return self._stop_cancelled(execution, tool_trace)
                executed = self._execute_tool(name, arguments)
                tool_trace.append(executed)
                execution["steps"].append({"stage": "execute", **executed, "status": "done" if executed["ok"] else "failed"})
                self._observe_and_verify(execution, subgoal.get("id"), executed)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or name,
                        "content": json.dumps(executed["result"]),
                    }
                )
        fallback = self._run_local(user_message, execution)
        fallback["mode"] = "local_fallback"
        fallback["tool_calls"] = tool_trace + fallback.get("tool_calls", [])
        if last_error:
            fallback["error"] = last_error
            fallback["cloud_error"] = True
            local_ok = any(call.get("ok") for call in (fallback.get("tool_calls") or []))
            reply = (fallback.get("reply") or "").rstrip()
            if local_ok:
                # Keep the successful local result. Do not dump provider quota text into chat.
                fallback["reply"] = reply
            else:
                fallback["reply"] = f"{reply}\n\n({last_error})" if reply else last_error
        return fallback

    def _execute_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if self._cancel_requested({"id": getattr(self, "_execution_id", "")}):
            return {"name": name, "arguments": arguments, "ok": False, "result": {"error": "cancelled"}}
        if name not in registered_capabilities(self.ctx.tools):
            executed = {"name": name, "arguments": arguments, "ok": False, "result": {"error": f"Unknown tool: {name}"}}
            self._emit("error", tool=name, status="failed", ok=False, reason=executed["result"]["error"])
            return executed
        started = time.time()
        self._emit(
            "tool_selected",
            tool=name,
            risk_level=classify_tool(name),
            arguments=redact(arguments or {}),
            status="running",
        )
        activity = activity_label_for(name)
        self._emit("tool_started", tool=name, arguments=redact(arguments or {}), status="running", activity=activity)
        self._emit("processing", status=activity.lower(), message=activity)
        self._emit("tool_progress", tool=name, status="running", message=activity)
        try:
            result = self.ctx.tools.run(name, arguments or {})
            ok = True
            if isinstance(result, dict):
                terminal = str(result.get("state") or "")
                if terminal in {EXEC_TIMEOUT, EXEC_CANCELLED, EXEC_ERROR}:
                    ok = False
                elif result.get("timed_out") or result.get("cancelled") or result.get("ok") is False:
                    if name in {"run_python", "run_code", "run_command", "test_project"}:
                        ok = False
            executed = {"name": name, "arguments": arguments, "ok": ok, "result": result}
        except ToolError as exc:
            sanitized_err = redact(str(exc))
            executed = {"name": name, "arguments": arguments, "ok": False, "result": {"error": sanitized_err}}
        duration_ms = int((time.time() - started) * 1000)
        executed["duration_ms"] = duration_ms
        summary = summarize_tool(name, executed["result"], executed["ok"])
        if executed["ok"]:
            self._emit("tool_completed", tool=name, status="success", ok=True, summary=summary, duration_ms=duration_ms)
        else:
            reason = str((executed["result"] or {}).get("error") or "Tool failed")
            self._emit("error", tool=name, status="failed", ok=False, reason=reason, summary=summary, duration_ms=duration_ms)
            self._emit("tool_completed", tool=name, status="failed", ok=False, reason=reason, summary=summary, duration_ms=duration_ms)
            if "circuit breaker" in reason.lower():
                self._emit("circuit_breaker_tripped", tool=name, reason=reason, execution_id=getattr(self, "_execution_id", None))
        try:
            self.ctx.memory.log_activity(
                "tool",
                name,
                json.dumps(executed["result"])[:400],
                ok=bool(executed["ok"]),
            )
        except Exception:
            pass
        return executed

    def _run_local(
        self,
        user_message: str,
        execution: dict[str, Any],
        context: dict[str, Any] | None = None,
        policy: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        context = context or build_operator_context(
            self.ctx, execution.get("session_id"), user_message, exclude_execution_id=execution.get("id")
        )
        reasoner = LocalReasoner(self)
        reasoner.context = context
        plan = reasoner.plan(user_message, context=context)
        steps = plan.get("steps") or []
        try:
            subgoals = subgoals_from_steps(steps, self.ctx.tools, intent=plan.get("intent") or "chat")
            if subgoals:
                topological_order(subgoals)
        except PlanError as exc:
            execution["intent"] = plan.get("intent") or "chat"
            execution["reply"] = f"PLAN ERROR: {exc}"
            self._set_status(execution, "error")
            self._emit("error", message=str(exc), execution_id=execution.get("id"), reason="plan_error")
            return {"reply": execution["reply"], "mode": "error", "tool_calls": [], "execution": execution, "error": str(exc)}
        effective_policy = merge_policy(getattr(self.ctx, "policy", DEFAULT_POLICY), policy or (execution.get("operator") or {}).get("policy"))
        task = build_task_model(
            intent=plan.get("intent") or "chat",
            goal=plan.get("goal") or user_message[:180],
            steps=steps,
            constraints=plan.get("constraints") or [],
            tools=self.ctx.tools,
            execution_state="PLANNING",
            subgoals=subgoals,
            context=context,
            policy=effective_policy,
        )
        execution["intent"] = task["intent"]
        execution["plan"] = task["planned_steps"]
        execution["operator"] = task
        self._set_status(execution, "planning", operator_state="PLANNING")
        self._emit("intent_detected", intent=task["intent"], goal=task["goal"], execution_id=execution.get("id"))
        self._emit(
            "plan_created",
            plan=task["planned_steps"],
            goal=task["goal"],
            required_tools=task["required_tools"],
            subgoals=task["subgoals"],
        )
        self._emit(
            "risk_assessed",
            risk_level=task["risk_level"],
            approval_required=task["approval_required"],
            constraints=task["constraints"],
        )
        self._emit("planning", intent=execution["intent"], plan=execution["plan"], status="planning")
        if plan.get("job"):
            job = self.ctx.memory.save_job(
                {
                    "kind": plan["job"].get("kind") or "remind",
                    "title": plan["job"].get("title") or user_message[:180],
                    "notes": "Recorded only. Not executed autonomously.",
                    "session_id": execution.get("session_id"),
                    "execution_id": execution.get("id"),
                    "status": "recorded",
                }
            )
            self._emit(
                "job_recorded",
                job_id=job["id"],
                kind=job["kind"],
                title=job["title"],
                autonomous=False,
                execution_id=execution.get("id"),
            )
            try:
                self.ctx.memory.log_activity("job", f"Recorded {job['kind']}", job["title"], ok=True)
            except Exception:
                pass
            execution["reply"] = (
                "I've noted that, but I will not run it in the background and it is not autonomous. "
                "Ask me when you want me to actually do the work."
            )
            execution["steps"].append({"stage": "job", "job_id": job["id"], "kind": job["kind"], "status": "recorded"})
            self._set_status(execution, "complete")
            return {"reply": execution["reply"], "mode": "job", "tool_calls": [], "execution": execution, "job": job}
        self._set_status(execution, "executing")
        execution["resume"] = {"kind": "local", "user_message": user_message, "mode": "local"}
        execution["steps"].append({"stage": "intent", "intent": execution["intent"]})
        execution["steps"].append({"stage": "plan", "plan": execution["plan"]})
        return self._finish_local(user_message, execution, steps, [], context=context)

    def _finish_local(
        self,
        user_message: str,
        execution: dict[str, Any],
        steps: list[dict[str, Any]],
        tool_trace: list[dict[str, Any]],
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        reasoner = LocalReasoner(self)
        reasoner.context = context or {}
        operator = execution.setdefault("operator", {})
        subgoals = operator.setdefault("subgoals", [])
        if steps and not subgoals:
            subgoals.extend(subgoals_from_steps(steps, self.ctx.tools, intent=execution.get("intent") or "tools"))
            operator["subgoals"] = subgoals
        try:
            order = topological_order(subgoals) if subgoals else []
        except PlanError as exc:
            execution["reply"] = f"PLAN ERROR: {exc}"
            self._set_status(execution, "error")
            return {"reply": execution["reply"], "mode": "error", "tool_calls": tool_trace, "execution": execution, "error": str(exc)}

        by_id = {item["id"]: item for item in subgoals}
        policy = operator.get("policy") or getattr(self.ctx, "policy", DEFAULT_POLICY)
        budget = (policy.get("budget") or {}) if isinstance(policy, dict) else {}
        max_steps = budget.get("max_steps")
        max_writes = budget.get("max_writes")
        max_duration = budget.get("max_duration_seconds")
        max_rate = budget.get("max_tool_calls_per_minute")
        while True:
            if self._cancel_requested(execution):
                return self._stop_cancelled(execution, tool_trace)
            acted = False
            skipped = False
            current = None

            start_time = execution.get("_start_time")
            if max_duration is not None and start_time is not None:
                elapsed = time.time() - start_time
                if elapsed >= float(max_duration):
                    for sg_id in order:
                        sg = by_id[sg_id]
                        if sg.get("status") == "pending":
                            sg["status"] = "skipped"
                            sg["rationale"] = f"Duration budget limit ({max_duration}s) reached"
                    self._emit(
                        "budget_exceeded",
                        budget="max_duration_seconds",
                        limit=float(max_duration),
                        current=round(elapsed, 2),
                        execution_id=execution.get("id"),
                    )
                    if hasattr(self.ctx, "record_policy_audit"):
                        self.ctx.record_policy_audit(
                            "budget_exceeded",
                            {"budget": "max_duration_seconds", "limit": float(max_duration), "current": round(elapsed, 2)},
                            execution_id=execution.get("id"),
                            session_id=execution.get("session_id"),
                        )
                    break

            if max_rate is not None and start_time is not None:
                elapsed_min = max(0.001, (time.time() - start_time) / 60.0)
                rate = len(tool_trace) / elapsed_min
                if rate >= float(max_rate) and len(tool_trace) >= int(max_rate):
                    for sg_id in order:
                        sg = by_id[sg_id]
                        if sg.get("status") == "pending":
                            sg["status"] = "skipped"
                            sg["rationale"] = f"Rate limit ({max_rate} calls/min) reached"
                    self._emit(
                        "budget_exceeded",
                        budget="max_tool_calls_per_minute",
                        limit=float(max_rate),
                        current=round(rate, 2),
                        execution_id=execution.get("id"),
                    )
                    if hasattr(self.ctx, "record_policy_audit"):
                        self.ctx.record_policy_audit(
                            "budget_exceeded",
                            {"budget": "max_tool_calls_per_minute", "limit": float(max_rate), "current": round(rate, 2)},
                            execution_id=execution.get("id"),
                            session_id=execution.get("session_id"),
                        )
                    break

            if max_steps is not None and len(tool_trace) >= int(max_steps):
                for sg_id in order:
                    sg = by_id[sg_id]
                    if sg.get("status") == "pending":
                        sg["status"] = "skipped"
                        sg["rationale"] = f"Step budget limit ({max_steps}) reached"
                self._emit(
                    "budget_exceeded",
                    budget="max_steps",
                    limit=int(max_steps),
                    current=len(tool_trace),
                    execution_id=execution.get("id"),
                )
                if hasattr(self.ctx, "record_policy_audit"):
                    self.ctx.record_policy_audit(
                        "budget_exceeded",
                        {"budget": "max_steps", "limit": int(max_steps), "current": len(tool_trace)},
                        execution_id=execution.get("id"),
                        session_id=execution.get("session_id"),
                    )
                break

            for sg_id in order:
                sg = by_id[sg_id]
                if sg.get("status") != "pending":
                    continue
                dep_result = self._dependency_state(sg, by_id)
                if dep_result == "skip":
                    sg["status"] = "skipped"
                    skipped = True
                    continue
                if dep_result == "wait":
                    continue
                current = sg
                break
            if current is None:
                if skipped:
                    continue
                break
            self._revalidate_subgoal(current)
            if current.get("status") == "blocked":
                skipped = True
                self._skip_dependents(execution, current.get("id"))
                continue
            name = current.get("capability") or ""
            arguments = current.get("arguments") or {}

            is_write = classify_tool(name) in {"MODIFY", "DESTRUCTIVE"} or name in {"write_file", "delete_file"}
            if is_write and max_writes is not None:
                executed_writes = sum(
                    1 for item in tool_trace
                    if classify_tool(item.get("name") or "") in {"MODIFY", "DESTRUCTIVE"} or item.get("name") in {"write_file", "delete_file"}
                )
                if executed_writes >= int(max_writes):
                    current["status"] = "skipped"
                    current["rationale"] = f"Write budget limit ({max_writes}) reached"
                    self._emit(
                        "budget_exceeded",
                        budget="max_writes",
                        limit=int(max_writes),
                        current=executed_writes,
                        capability=name,
                        execution_id=execution.get("id"),
                    )
                    if hasattr(self.ctx, "record_policy_audit"):
                        self.ctx.record_policy_audit(
                            "budget_exceeded",
                            {"budget": "max_writes", "limit": int(max_writes), "current": executed_writes, "capability": name},
                            execution_id=execution.get("id"),
                            session_id=execution.get("session_id"),
                        )
                    self._skip_dependents(execution, current.get("id"))
                    skipped = True
                    continue

            allowed, reason = is_tool_allowed(name, policy)
            if not allowed:
                current["status"] = "blocked"
                current["rationale"] = reason
                self._emit(
                    "policy_violation",
                    violation_type="denied_tool",
                    tool=name,
                    reason=reason,
                    execution_id=execution.get("id"),
                )
                if hasattr(self.ctx, "record_policy_audit"):
                    self.ctx.record_policy_audit(
                        "tool_denied",
                        {"tool": name, "reason": reason},
                        execution_id=execution.get("id"),
                        session_id=execution.get("session_id"),
                    )
                self._skip_dependents(execution, current.get("id"))
                skipped = True
                continue

            if name in {"write_file", "delete_file"}:
                path = arguments.get("path")
                protected, reason = is_path_protected(path, policy)
                if protected:
                    current["status"] = "blocked"
                    current["rationale"] = reason
                    self._emit(
                        "policy_violation",
                        violation_type="protected_path",
                        tool=name,
                        path=path,
                        reason=reason,
                        execution_id=execution.get("id"),
                    )
                    if hasattr(self.ctx, "record_policy_audit"):
                        self.ctx.record_policy_audit(
                            "protected_path_blocked",
                            {"tool": name, "path": path, "reason": reason},
                            execution_id=execution.get("id"),
                            session_id=execution.get("session_id"),
                        )
                    self._skip_dependents(execution, current.get("id"))
                    skipped = True
                    continue

            requires = server_requires_approval(name, self.ctx.tools, arguments)
            if requires:
                current["status"] = "waiting_approval"
                remaining = [
                    {"name": by_id[item]["capability"], "arguments": by_id[item].get("arguments") or {}, "subgoal_id": item}
                    for item in order
                    if by_id[item].get("status") == "pending"
                ]
                self._set_status(execution, "awaiting_approval")
                execution["pending"] = self._pending_payload(name, arguments, current["id"])
                execution["resume"] = {
                    "kind": "local",
                    "remaining": remaining,
                    "user_message": user_message,
                    "mode": "local",
                    "current_subgoal_id": current["id"],
                }
                execution["reply"] = f"Approval required to run `{name}` on {arguments.get('path', 'the workspace')}."
                self._emit(
                    "approval_required",
                    tool=name,
                    arguments=redact(arguments),
                    message=execution["reply"],
                    execution_id=execution.get("id"),
                    risk_level=classify_tool(name),
                    subgoal_id=current["id"],
                    fingerprint=execution["pending"]["fingerprint"],
                )
                return {
                    "reply": execution["reply"],
                    "mode": "local",
                    "tool_calls": tool_trace,
                    "execution": execution,
                }
            self._set_status(execution, "executing", operator_state="EXECUTING")
            current["status"] = "running"
            executed = self._execute_tool(name, arguments)
            tool_trace.append(executed)
            execution["steps"].append({"stage": "observe", **executed, "status": "done" if executed["ok"] else "failed"})
            self._observe_and_verify(execution, current["id"], executed)
            acted = True
            extra = reasoner.follow_up(user_message, tool_trace)
            start = len(subgoals) + 1
            for item in extra:
                sig = (item["name"], json.dumps(item.get("arguments") or {}, sort_keys=True))
                seen = {(t.get("name"), json.dumps(t.get("arguments") or {}, sort_keys=True)) for t in tool_trace}
                seen |= {
                    (sg.get("capability"), json.dumps(sg.get("arguments") or {}, sort_keys=True))
                    for sg in subgoals
                }
                if sig in seen:
                    continue
                added = subgoals_from_steps(
                    [item],
                    self.ctx.tools,
                    intent=execution.get("intent") or "tools",
                    start=start,
                    chain=False,
                    depends_on=[current["id"]],
                )
                subgoals.extend(added)
                start += len(added)
            operator["subgoals"] = subgoals
            by_id = {item["id"]: item for item in subgoals}
            try:
                order = topological_order(subgoals)
            except PlanError as exc:
                execution["reply"] = f"PLAN ERROR: {exc}"
                self._set_status(execution, "error")
                return {"reply": execution["reply"], "mode": "error", "tool_calls": tool_trace, "execution": execution, "error": str(exc)}
            if current.get("status") == "failed":
                self._skip_dependents(execution, current["id"])
            if not acted and not skipped:
                break

        self._set_status(execution, "verifying")
        reply = reasoner.compose(
            user_message,
            {
                "intent": execution["intent"],
                "steps": execution["plan"],
                "goal": (execution.get("operator") or {}).get("goal"),
                "constraints": (execution.get("operator") or {}).get("constraints") or [],
            },
            tool_trace,
        )
        execution["reply"] = reply
        self._remember_outcomes(execution, tool_trace)
        self._set_status(execution, "complete")
        execution["steps"].append({"stage": "verify", "status": "complete"})
        return {"reply": reply, "mode": "local", "tool_calls": tool_trace, "execution": execution}

    def _pending_payload(self, name: str, arguments: dict[str, Any], subgoal_id: str | None, call_id: str | None = None) -> dict[str, Any]:
        payload = {
            "name": name,
            "arguments": arguments or {},
            "subgoal_id": subgoal_id,
            "fingerprint": action_fingerprint(name, arguments or {}),
        }
        if call_id:
            payload["call_id"] = call_id
        return payload

    def _approval_matches(self, execution: dict[str, Any], pending: dict[str, Any]) -> bool:
        name = pending.get("name") or ""
        arguments = pending.get("arguments") or {}
        stored = pending.get("fingerprint")
        live = action_fingerprint(name, arguments)
        if stored and stored != live:
            return False
        sg_id = pending.get("subgoal_id")
        if sg_id:
            subgoals = (execution.get("operator") or {}).get("subgoals") or []
            match = next((item for item in subgoals if item.get("id") == sg_id), None)
            if match:
                if match.get("capability") != name:
                    return False
                planned = action_fingerprint(match.get("capability") or "", match.get("arguments") or {})
                if stored and planned != stored:
                    return False
                if planned != live:
                    return False
        return True

    def _revalidate_subgoal(self, subgoal: dict[str, Any]) -> None:
        name = subgoal.get("capability") or ""
        if name and name not in registered_capabilities(self.ctx.tools):
            subgoal["status"] = "blocked"
            subgoal["rationale"] = f"capability `{name}` is not registered"
            return
        subgoal["requires_approval"] = server_requires_approval(name, self.ctx.tools, subgoal.get("arguments") or {})
        subgoal["risk"] = classify_tool(name) if name else "READ_ONLY"

    def _dependency_state(self, subgoal: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> str:
        for dep in subgoal.get("depends_on") or []:
            other = by_id.get(dep)
            if not other:
                return "skip"
            status = other.get("status")
            if status in {"failed", "blocked", "skipped"}:
                return "skip"
            if status != "done":
                return "wait"
        return "ready"

    def _mark_subgoal(self, execution: dict[str, Any], subgoal_id: str | None, status: str) -> None:
        if not subgoal_id:
            return
        for item in (execution.get("operator") or {}).get("subgoals") or []:
            if item.get("id") == subgoal_id:
                item["status"] = status
                return

    def _skip_dependents(self, execution: dict[str, Any], failed_id: str | None) -> None:
        if not failed_id:
            return
        subgoals = (execution.get("operator") or {}).get("subgoals") or []
        changed = True
        while changed:
            changed = False
            by_id = {item["id"]: item for item in subgoals}
            for item in subgoals:
                if item.get("status") != "pending":
                    continue
                if self._dependency_state(item, by_id) == "skip":
                    item["status"] = "skipped"
                    changed = True

    def _observe_and_verify(self, execution: dict[str, Any], subgoal_id: str | None, executed: dict[str, Any]) -> dict[str, Any]:
        self._set_status(execution, "executing", operator_state="OBSERVING")
        self._emit(
            "observation",
            tool=executed.get("name"),
            ok=executed.get("ok"),
            summary=summarize_tool(executed.get("name") or "", executed.get("result"), bool(executed.get("ok"))),
            subgoal_id=subgoal_id,
        )
        subgoals = (execution.get("operator") or {}).get("subgoals") or []
        subgoal = next((item for item in subgoals if item.get("id") == subgoal_id), None)
        if subgoal is None:
            subgoal = {
                "id": subgoal_id,
                "capability": executed.get("name"),
                "arguments": executed.get("arguments") or {},
                "expected_result": "observable tool output",
            }
        self._set_status(execution, "verifying")
        record = verify_subgoal(subgoal, executed, workspace=self.ctx.workspace, memory=self.ctx.memory)
        if subgoal_id:
            subgoal["status"] = "done" if record["passed"] and executed.get("ok") else "failed"
            if executed.get("ok") is False:
                subgoal["status"] = "failed"
            elif not record["passed"]:
                subgoal["status"] = "failed"
        operator = execution.setdefault("operator", {})
        verification = operator.setdefault("verification", {"items": [], "last": None})
        verification.setdefault("items", []).append(record)
        verification["last"] = record
        self._emit(
            "verification",
            status="verified" if record["passed"] else "failed",
            expected=record["expected"],
            observed=record["observed"],
            passed=record["passed"],
            subgoal_id=record.get("subgoal_id"),
            capability=record.get("capability"),
        )
        return record

    def _attach_tool_subgoal(self, execution: dict[str, Any], name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        operator = execution.setdefault("operator", {})
        subgoals = operator.setdefault("subgoals", [])
        for item in subgoals:
            if item.get("capability") == name and item.get("arguments") == (arguments or {}) and item.get("status") in {"pending", "waiting_approval", "running"}:
                return item
        added = make_subgoal(
            subgoal_id=f"sg_{len(subgoals) + 1}",
            capability=name,
            arguments=arguments or {},
            intent=execution.get("intent") or "llm-reason",
            tools=self.ctx.tools,
        )
        subgoals.append(added)
        operator["subgoals"] = subgoals
        return added

    def _remember_fact(self, key: str, value: str, category: str = "runs", scope: str = "session") -> None:
        try:
            self.ctx.memory.remember(
                key=str(key)[:80],
                value=str(value)[:200],
                category=category,
                source="agent",
                scope=scope,
            )
        except Exception:
            pass

    def _remember_outcomes(self, execution: dict[str, Any], tool_trace: list[dict[str, Any]]) -> None:
        intent = str(execution.get("intent") or "task").replace(" ", "_")[:40]
        failed = [item for item in tool_trace if item.get("name") and item.get("ok") is False]
        if failed:
            last = failed[-1]
            self._remember_fact(f"last_failure_{last.get('name')}", json.dumps(last.get("result") or {})[:200], category="runs", scope="session")
        elif tool_trace:
            self._remember_fact(f"last_success_{intent}", (execution.get("reply") or "ok")[:200], category="runs", scope="session")


class LocalReasoner:
    """Deterministic tool-using reasoner used when no LLM key is configured."""

    def __init__(self, agent: KryptonAgent) -> None:
        self.agent = agent
        self.context: dict[str, Any] = {}

    def plan(self, message: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        text = message.strip()
        lower = text.lower()
        steps: list[dict[str, Any]] = []
        context = context if context is not None else self.context
        goal = text[:180]
        constraints: list[str] = []

        def has_word(*words: str) -> bool:
            return any(re.search(rf"\b{re.escape(word)}\b", lower) for word in words)

        cont = context.get("continuation") if isinstance(context, dict) else None
        if re.search(r"\bcontinue later\b", lower) or re.search(r"\b(save|defer) (this|it) for later\b", lower):
            return {
                "intent": "job",
                "goal": text[:180],
                "constraints": ["not_autonomous"],
                "job": {"kind": "continue", "title": text[:180]},
                "steps": [],
            }
        if re.search(r"\bremind me\b", lower):
            return {
                "intent": "job",
                "goal": text[:180],
                "constraints": ["not_autonomous"],
                "job": {"kind": "remind", "title": text[:180]},
                "steps": [],
            }
        if re.search(r"\bwatch\b", lower) and not has_word("search"):
            return {
                "intent": "job",
                "goal": text[:180],
                "constraints": ["not_autonomous"],
                "job": {"kind": "watch", "title": text[:180]},
                "steps": [],
            }
        if cont and re.search(r"\b(continue|retry|try again|resume|keep going|that task)\b", lower):
            if cont.get("status") == "awaiting_approval":
                constraints.append("approval_required")
                return {
                    "intent": "chat",
                    "goal": "previous run is waiting for approval",
                    "constraints": constraints,
                    "steps": [],
                }
            failed = cont.get("failed_tool") or {}
            if failed.get("name"):
                steps.append({"name": failed["name"], "arguments": failed.get("arguments") or {}})
                return {
                    "intent": "tools",
                    "goal": f"continue failed {failed['name']}",
                    "constraints": constraints,
                    "steps": steps,
                }

        remember_match = re.search(
            r"(?:remember|store|save)(?:\s+that)?\s+(.+?)\s+(?:is|:)\s+(.+?)(?:\.|$)",
            text,
            flags=re.I,
        )
        stored = False
        if remember_match and not re.search(r"\b(what|recall|did i)\b", lower):
            scope = "user"
            if re.search(r"\b(project|workspace|repo|codebase)\b", lower):
                scope = "project"
            steps.append(
                {
                    "name": "remember",
                    "arguments": {
                        "key": remember_match.group(1).strip(" '\"."),
                        "value": remember_match.group(2).strip(" '\"."),
                        "category": "project" if scope == "project" else "general",
                        "scope": scope,
                    },
                }
            )
            stored = True

        device_exclusive = exclusive_device_steps(text)
        if device_exclusive:
            return {
                "intent": "tools",
                "goal": goal,
                "constraints": constraints,
                "steps": device_exclusive,
            }

        recall_match = re.search(
            r"(?:what(?:'s| is)|recall|remember(?:ed)?)\s+(?:my\s+)?(.+?)(?:\?|$)",
            lower,
        )
        if not stored and (
            has_word("recall")
            or "what is my" in lower
            or "what's my" in lower
            or "do you remember" in lower
            or "what did i" in lower
        ):
            key = ""
            if recall_match:
                key = recall_match.group(1)
                key = re.sub(r"^(my|the)\s+", "", key).strip(" ?.")
            steps.append({"name": "recall", "arguments": {"key": key, "query": key or text}})

        if has_word("forget"):
            key = re.sub(r".*\bforget(?:\s+my)?\s+", "", lower).strip(" ?.")
            if key:
                steps.append({"name": "forget", "arguments": {"key": key}})

        if "list memory" in lower or "show memory" in lower or "what do you know" in lower or "memory list" in lower:
            scope = ""
            if "project" in lower:
                scope = "project"
            elif "user" in lower:
                scope = "user"
            elif "session" in lower:
                scope = "session"
            steps.append({"name": "list_memory", "arguments": {"scope": scope} if scope else {}})

        if re.search(r"\bclear memory\b", lower) or re.search(r"\bforget everything\b", lower):
            steps.append({"name": "clear_memory", "arguments": {}})

        math_match = re.search(r"(?:calculate|compute|what is|what's)\s+(.+)$", lower)
        bare_math = re.fullmatch(r"[\d\.\s\+\-\*\/\%\^\(\)]+", text)
        if lower.startswith("calculate") or lower.startswith("compute") or bare_math:
            if lower.startswith("calculate") or lower.startswith("compute"):
                expression = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else text
            else:
                expression = text
            steps.append({"name": "calculate", "arguments": {"expression": expression.strip()}})
        elif math_match and re.search(r"[\d\+\-\*\/]", math_match.group(1)):
            steps.append({"name": "calculate", "arguments": {"expression": math_match.group(1).strip()}})

        if has_word("time", "today", "clock") or re.search(r"\b(what|current)\s+date\b", lower) or re.search(r"\butc\b", lower):
            steps.append({"name": "current_time", "arguments": {}})

        if has_word("plan", "planning") or "break down" in lower or "how should i" in lower:
            steps.append({"name": "plan_tasks", "arguments": {"goal": text}})

        if "list files" in lower or "list workspace" in lower:
            steps.append({"name": "list_workspace", "arguments": {}})
        elif re.search(r"\bworkspace\b", lower) and re.search(
            r"\b(check|changed|changes|inspect|status|summarize|what changed)\b", lower
        ):
            steps.append({"name": "list_workspace", "arguments": {}})
        elif "what changed" in lower:
            steps.append({"name": "list_workspace", "arguments": {}})

        write_match = re.search(
            r"(?:write|save|create file)\s+(\S+\.\w{1,8})\s+(?:with|:)\s+(.+)$",
            text,
            flags=re.I | re.S,
        )
        if write_match:
            steps.append(
                {
                    "name": "write_file",
                    "arguments": {"path": write_match.group(1).strip(), "content": write_match.group(2).strip()},
                }
            )
        delete_match = re.search(r"delete file\s+(\S+)", lower)
        if delete_match:
            steps.append({"name": "delete_file", "arguments": {"path": delete_match.group(1).strip()}})
        read_match = re.search(r"(?:read|open|show) file\s+(\S+)", lower)
        if read_match:
            steps.append({"name": "read_file", "arguments": {"path": read_match.group(1).strip()}})

        # Phase 17/21: 3D holographic workspace (spawn, edit, import, code)
        steps.extend(plan_scene_steps(text, scene=getattr(self.agent.ctx, "scene", None)))
        scene_planned = any(step["name"] in {"display_3d_object", "edit_3d_scene", "search_3d_asset", "import_3d_asset", "run_scene_code"} for step in steps)

        # News and current events
        if (
            has_word("news", "headlines", "khabar", "samachar")
            or "latest news" in lower
            or "news summary" in lower
            or re.search(r"what(?:'s| is) happening", lower)
            or re.search(r"what happened", lower)
            or re.search(r"happening with", lower)
            or re.search(r"latest information", lower)
            or re.search(r"\b(news|headlines|khabar|samachar).{0,16}\b(dikhao|dikha|sunao|batao)\b", lower)
            or re.search(r"\b(dikhao|sunao).{0,16}\b(news|khabar|samachar)\b", lower)
        ):
            news_topic = re.sub(
                r"^(please\s+)?(get|read|show|tell me|fetch|what is the|what's the|find)?\s*(latest|recent)?\s*(news|headlines|information|khabar|samachar)?\s*(about|on|for|with)?\s*",
                "",
                text,
                flags=re.I,
            ).strip(" ?.")
            news_topic = re.sub(r"^(what(?:'s| is) happening(?: with)?|what happened(?: in| with)?)\s*", "", news_topic, flags=re.I)
            news_topic = re.sub(r"\b(dikhao|dikha|sunao|batao|karo|please)\b", "", news_topic, flags=re.I).strip(" ?.")
            if news_topic.lower() in {"", "latest", "recent", "today", "top stories"}:
                news_topic = "top stories"
            steps.append({"name": "get_news", "arguments": {"query": news_topic}})

        project_kind = detect_project_kind(text)
        if not scene_planned and project_kind:
            steps.append({"name": "scaffold_project", "arguments": {"kind": project_kind}})
            if project_kind == "python_calculator":
                steps.append({"name": "run_python", "arguments": {"path": "projects/python_calculator/calculator.py", "args": "12*8"}})
            elif project_kind and project_kind != "dark_mode" and re.search(r"\bdark mode\b", lower):
                steps.append({"name": "scaffold_project", "arguments": {"kind": "dark_mode"}})

        page_url = extract_url(text)
        if page_url and re.search(r"\b(read|summarize|inspect|article|this page|this website|this site)\b", lower):
            steps.append({"name": "read_webpage", "arguments": {"url": page_url}})
        elif re.search(r"\b(read this article|summarize this (article|page)|inspect this page)\b", lower) and page_url:
            steps.append({"name": "read_webpage", "arguments": {"url": page_url}})

        if (
            "[attached" in lower
            or re.search(
                r"\b(summarize this|what does this file|this file contain|explain this data|analyze this file|this photo|this image|this picture|what's in this|what is in this|describe this|what is this|what's this|ye kya hai|is image|is photo|image ko analyze|photo ko analyze|analyze karo|ye photo|ye image)\b",
                lower,
            )
        ):
            path_match = re.search(r"([\w./-]+\.(?:txt|csv|json|pdf|md|html|png|jpg|jpeg|webp|gif))", lower)
            last = ""
            try:
                facts = self.ctx.memory.search_facts("last_attachment_path", limit=4)
                last = next((item.get("value") for item in facts if item.get("key") == "last_attachment_path"), "") or ""
            except Exception:
                last = ""
            chosen = ""
            if path_match:
                candidate = path_match.group(1)
                if last and candidate in last:
                    chosen = last
                elif "/" in candidate or candidate.startswith("uploads/"):
                    chosen = candidate
                else:
                    chosen = last or f"uploads/{candidate}"
            else:
                chosen = last
            if chosen and (is_internal_path(chosen) or str(chosen).lower().endswith("inbox.md")):
                chosen = ""
            if chosen and not re.search(r"\.(png|jpe?g|webp|gif|txt|csv|json|pdf|md|html)$", str(chosen), re.I):
                chosen = ""
            if chosen:
                steps.append({"name": "analyze_file", "arguments": {"path": chosen}})
            else:
                steps.append({"name": "analyze_file", "arguments": {"path": "", "filename": ""}})

        # Phase 17: Coding Agent commands
        # "create a python file", "create a file", "make a python file"
        create_file_match = re.search(
            r"(?:create|make|generate|build|write)(?:\s+a|\s+an)?\s+(?:python|javascript|markdown|text|html|css|json)?\s*file(?:\s+called|\s+named|\s+at)?\s*(\S+\.\w{1,8})?(?:\s+(?:with|containing)\s+(.+))?",
            text,
            flags=re.I | re.S,
        )
        if not write_match and not scene_planned and not project_kind and (lower.startswith("create a python file") or lower.startswith("create python file") or lower.startswith("create a file") or (has_word("create", "make") and re.search(r"\bfile\b", lower))):
            filename = "main.py"
            file_content = 'def main():\n    print("Hello from KRYPTON")\n\nif __name__ == "__main__":\n    main()\n'
            if create_file_match and create_file_match.group(1):
                filename = create_file_match.group(1).strip()
            elif "python" in lower:
                filename = "script.py" if "script" in lower else "app.py" if "app" in lower else "main.py"
            if create_file_match and create_file_match.group(2):
                file_content = create_file_match.group(2).strip()
            steps.append({"name": "write_file", "arguments": {"path": filename, "content": file_content}})

        # "modify this file", "modify file", "update file", "edit file"
        modify_match = re.search(
            r"(?:modify|update|edit|change)\s+(?:this\s+file|file)\s*(\S+\.\w{1,8})?(?:\s+(?:with|to|as)\s+(.+))?",
            text,
            flags=re.I | re.S,
        )
        if modify_match and not write_match:
            filepath = modify_match.group(1).strip() if modify_match.group(1) else "main.py"
            new_content = modify_match.group(2).strip() if modify_match.group(2) else '# Updated by KRYPTON coding agent\ndef hello():\n    return "KRYPTON updated"\n'
            steps.append({"name": "write_file", "arguments": {"path": filepath, "content": new_content}})

        if re.search(r"\b(run this|run the code|run it|execute the (code|script|file)|test the code|run the script)\b", lower):
            path_match = re.search(r"([\w./-]+\.py)", lower)
            py_path = path_match.group(1) if path_match else "main.py"
            try:
                files = self.ctx.workspace.list_tree()
                py_files = [item["path"] for item in files if item.get("kind") == "file" and str(item.get("path") or "").endswith(".py")]
                if not path_match and any(str(path).endswith("projects/python_calculator/calc.py") for path in py_files):
                    py_path = "projects/python_calculator/calc.py"
            except Exception:
                pass
            steps.append({"name": "run_python", "arguments": {"path": py_path}})

        # "fix this error", "fix error", "fix the bug"
        if "fix this error" in lower or "fix error" in lower or "fix the bug" in lower or "fix bug" in lower:
            # First list or read the current workspace file to diagnose
            steps.append({"name": "list_workspace", "arguments": {}})
            steps.append({"name": "read_file", "arguments": {"path": "main.py"}})

        # "explain this code", "explain code", "explain the code"
        if "explain this code" in lower or "explain code" in lower or "explain the code" in lower:
            # Read the workspace code file to provide explanation
            steps.append({"name": "read_file", "arguments": {"path": "main.py"}})

        if not scene_planned and (
            has_word("search")
            or "look up" in lower
            or "find online" in lower
            or "web search" in lower
            or re.search(r"\b(explain|compare|find information)\b", lower)
        ) and "explain this code" not in lower and "explain code" not in lower:
            query = re.sub(
                r"^(please\s+)?(search|look up|find online|web search|explain|compare|find information about|find information)\s+(for\s+)?",
                "",
                text,
                flags=re.I,
            )
            steps.append({"name": "web_search", "arguments": {"query": query or text}})

        steps.extend(plan_device_steps(text))

        unique: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for step in steps:
            key = (step["name"], json.dumps(step.get("arguments") or {}, sort_keys=True))
            if key in seen:
                continue
            seen.add(key)
            unique.append(step)
        unique = remap_planned_steps(unique, text)
        if not scene_planned and detect_project_kind(text) == "python_calculator":
            if not any(step["name"] == "run_python" for step in unique):
                unique.append({"name": "run_python", "arguments": {"path": "projects/python_calculator/calculator.py", "args": "12*8"}})
        if re.search(r"\bdark mode\b", lower) and not any(step["name"] == "scaffold_project" and (step.get("arguments") or {}).get("kind") == "dark_mode" for step in unique):
            if detect_project_kind(text) != "dark_mode":
                unique.append({"name": "scaffold_project", "arguments": {"kind": "dark_mode"}})
        return {
            "intent": "tools" if unique else "chat",
            "goal": goal,
            "constraints": constraints,
            "steps": unique,
        }

    def follow_up(self, message: str, tool_trace: list[dict[str, Any]]) -> list[dict[str, Any]]:
        extra: list[dict[str, Any]] = []
        lower = message.lower()
        listed = next((call for call in tool_trace if call.get("name") == "list_workspace" and call.get("ok")), None)
        already = {(call.get("name"), json.dumps(call.get("arguments") or {}, sort_keys=True)) for call in tool_trace}
        if listed and re.search(r"\b(remember|count|how many)\b", lower):
            files = [item for item in (listed.get("result") or {}).get("files") or [] if item.get("kind") == "file"]
            step = {
                "name": "remember",
                "arguments": {
                    "key": "workspace_file_count",
                    "value": str(len(files)),
                    "category": "project",
                },
            }
            key = (step["name"], json.dumps(step["arguments"], sort_keys=True))
            if key not in already:
                extra.append(step)
        if listed and re.search(r"\b(changed|changes|inspect|check)\b", lower):
            files = [item for item in (listed.get("result") or {}).get("files") or [] if item.get("kind") == "file"]
            paths = {item.get("path") for item in files}
            candidates: list[str] = []
            for msg in reversed((self.context or {}).get("session") or []):
                for match in re.findall(r"[\w./-]+\.\w{1,8}", str(msg.get("content") or "")):
                    if match in paths and match not in candidates:
                        candidates.append(match)
            if not candidates:
                for item in files:
                    path = item.get("path") or ""
                    if path.startswith("notes/") and path.endswith(".md") and path not in candidates:
                        candidates.append(path)
            for path in candidates[:2]:
                step = {"name": "read_file", "arguments": {"path": path}}
                key = (step["name"], json.dumps(step["arguments"], sort_keys=True))
                if key not in already:
                    extra.append(step)
                    already.add(key)
        news = next((call for call in tool_trace if call.get("name") == "get_news" and call.get("ok")), None)
        if news and re.search(r"\b(explain|read|summarize|happening|today)\b", lower):
            items = (news.get("result") or {}).get("items") or []
            url = (items[0] or {}).get("url") if items else ""
            if url:
                step = {"name": "read_article", "arguments": {"url": url}}
                key = (step["name"], json.dumps(step["arguments"], sort_keys=True))
                if key not in already:
                    extra.append(step)
        return extra

    def compose(self, message: str, plan: dict[str, Any], tool_trace: list[dict[str, Any]]) -> str:
        lower = message.lower()
        if not tool_trace:
            if plan.get("constraints") and "approval_required" in (plan.get("constraints") or []):
                return "That previous change is still waiting for your approval. I will not skip it."
            if plan.get("intent") == "job" or plan.get("job"):
                return (
                    "I've noted that, but I will not run it in the background and it is not autonomous. "
                    "Ask me when you want the work done."
                )
            return self._chat(message)

        simple = len(tool_trace) == 1 and tool_trace[0].get("name") in {"calculate", "current_time"}
        result_lines = []
        for call in tool_trace:
            name = call["name"]
            result = call["result"]
            if not call["ok"]:
                result_lines.append(f"- {name} error: {result.get('error')}")
                continue
            if name == "calculate":
                result_lines.append(f"- Result: {result['expression']} = {result['result']}")
            elif name == "current_time":
                result_lines.append(f"- Current time: {result['human']}")
            elif name == "remember":
                result_lines.append(f"- Stored memory `{result['key']}` = {result['value']}")
            elif name == "recall":
                if result.get("status") == "found":
                    fact = result["fact"]
                    result_lines.append(f"- Recalled `{fact['key']}` = {fact['value']}")
                elif result.get("facts"):
                    facts = "; ".join(f"{item['key']}={item['value']}" for item in result["facts"])
                    result_lines.append(f"- Memory search: {facts}")
                else:
                    result_lines.append("- No matching memory found.")
            elif name == "forget":
                result_lines.append(f"- Forget `{result['key']}`: {result['status']}")
            elif name == "list_memory":
                facts = result.get("facts") or []
                if not facts:
                    result_lines.append("- Memory is empty.")
                else:
                    rendered = ", ".join(f"{item['key']}={item['value']}" for item in facts)
                    result_lines.append(f"- Known facts: {rendered}")
            elif name == "plan_tasks":
                numbered = "\n".join(f"  {i}. {step}" for i, step in enumerate(result["steps"], 1))
                result_lines.append(f"- Plan for {result['goal']}:\n{numbered}")
            elif name == "list_workspace":
                file_names = [item["path"] for item in (result.get("files") or []) if item.get("kind") == "file"][:12]
                result_lines.append(f"- Workspace files: {', '.join(file_names) or '(empty)'}")
                known_count = next(
                    (item for item in (self.context or {}).get("memories") or [] if item.get("key") == "workspace_file_count"),
                    None,
                )
                actual = len([item for item in (result.get("files") or []) if item.get("kind") == "file"])
                if known_count:
                    result_lines.append(
                        f"- Compared with remembered count {known_count.get('value')}: now {actual} files."
                    )
            elif name == "read_file":
                result_lines.append(f"- Read `{result.get('path')}` ({len(result.get('content') or '')} chars)")
            elif name == "write_file":
                result_lines.append(f"- Wrote `{result.get('path')}`")
            elif name == "delete_file":
                result_lines.append(f"- Deleted `{result.get('deleted') or result.get('path')}`")
            elif name == "read_webpage" or name == "read_article":
                if result.get("status") != "ok":
                    result_lines.append(f"- {result.get('error') or 'Could not read that page.'}")
                else:
                    result_lines.append(f"- {result.get('title')}: {result.get('summary') or result.get('snippet') or (result.get('text') or '')[:400]}")
            elif name == "analyze_file":
                result_lines.append(f"- {result.get('summary') or result.get('error') or 'File analyzed.'}")
            elif name == "scaffold_project":
                files = ", ".join(result.get("written") or [])
                result_lines.append(f"- Created {result.get('kind')} project files: {files}")
            elif name == "run_python":
                out = (result.get("stdout") or "").strip() or (result.get("stderr") or "").strip() or "(no output)"
                code = result.get("code")
                result_lines.append(f"- Ran `{result.get('path')}` (exit {code}): {out[:400]}")
            elif name == "clear_memory":
                result_lines.append(f"- Cleared {result.get('deleted') or 0} memories.")
            elif name == "web_search":
                if result.get("status") != "ok" or not result.get("results"):
                    error = result.get("error") or "no results"
                    result_lines.append(f"- Web search unavailable ({error}).")
                else:
                    result_lines.append("- Web results:")
                    for item in result["results"][:5]:
                        result_lines.append(f"  • {item['title']} — {item['url']}")
            elif name == "get_news":
                items = result.get("items") or []
                if not items:
                    if result.get("status") == "no_new":
                        result_lines.append(f"- {result.get('message') or 'No new trusted articles since the last refresh.'}")
                    elif result.get("status") == "unavailable" or result.get("errors"):
                        result_lines.append(f"- {result.get('message') or 'Trusted news feeds are unavailable right now.'}")
                    else:
                        result_lines.append(f"- {result.get('message') or 'No trusted headlines matched that request.'}")
                else:
                    result_lines.append(f"- Official news for {result.get('query')}:")
                    for item in items[:5]:
                        pub = (item.get("published_at") or "").replace("T", " ")[:16]
                        src = item.get("source") or "News"
                        snippet = (item.get("snippet") or "").strip()
                        line = f"  • [{src} | {pub}] {item.get('title')} — {item.get('url')}"
                        if snippet:
                            line += f" — {snippet[:160]}"
                        result_lines.append(line)
            elif name == "display_3d_object":
                origin = "imported GLB/GLTF" if result.get("imported") else "procedural holographic model"
                extra = ""
                if result.get("fallback"):
                    extra = " External asset unavailable; used a local approximation."
                result_lines.append(f"- Displayed 3D {result.get('name')} in workspace ({origin}).{extra}")
            elif name == "edit_3d_scene":
                if result.get("status") in {"edited", "deleted", "displayed"}:
                    result_lines.append(f"- {result.get('message') or 'Updated the 3D scene.'}")
                else:
                    result_lines.append(f"- 3D edit did not apply: {result.get('error') or result.get('status')}")
            elif name == "search_3d_asset":
                hits = result.get("hits") or []
                if hits:
                    result_lines.append(f"- Found {len(hits)} compatible 3D asset(s):")
                    for item in hits[:3]:
                        result_lines.append(f"  • {item.get('title')} — {item.get('url')}")
                else:
                    result_lines.append(f"- {result.get('message') or 'No compatible GLB/GLTF asset found; procedural fallback is available.'}")
            elif name == "import_3d_asset":
                if result.get("imported") and not result.get("fallback"):
                    result_lines.append(f"- Imported {result.get('format') or 'GLB/GLTF'} into the holographic workspace.")
                else:
                    result_lines.append(f"- {result.get('message') or 'Used a procedural holographic approximation.'}")
            elif name == "run_scene_code":
                if result.get("status") in {"ok", "partial", "displayed"}:
                    result_lines.append("- Ran scene code and updated the 3D workspace.")
                else:
                    result_lines.append(f"- Scene code did not run: {result.get('error') or result.get('status')}")
            elif name == "device_control":
                status = result.get("status")
                cap = result.get("capability") or "device"
                if status == "executed":
                    result_lines.append(f"- {result.get('message') or cap + ' updated'}")
                elif status == "needs_permission":
                    result_lines.append(
                        f"- {cap} needs Android permission `{result.get('permission')}`. Grant it in the system prompt, then retry."
                    )
                elif status == "opens_system_ui":
                    result_lines.append(
                        f"- {result.get('reason') or result.get('message') or 'Opened Android settings for confirmation.'}"
                    )
                elif status == "unavailable":
                    result_lines.append(
                        f"- {cap} is unavailable: {result.get('reason') or result.get('message') or 'Android APIs are not bound.'}"
                    )
                else:
                    result_lines.append(f"- {cap}: {result.get('reason') or result.get('message') or status}")
            elif name == "open_settings":
                result_lines.append(f"- Opened Android settings `{result.get('settings_action') or result.get('panel')}`.")
            elif name == "open_app":
                if result.get("fallback") == "url" or result.get("url"):
                    result_lines.append(f"- {result.get('message') or 'Opened website because the app is not installed.'}")
                elif result.get("status") == "executed":
                    result_lines.append(f"- Opened app `{result.get('app') or result.get('package')}`.")
                else:
                    result_lines.append(f"- {result.get('message') or result.get('reason') or 'App was not opened.'}")
            elif name == "open_url":
                if result.get("status") == "executed":
                    result_lines.append(f"- Opened {result.get('url')} in the browser. No further site actions were taken.")
                else:
                    result_lines.append(f"- URL not opened: {result.get('reason') or result.get('message')}")
            elif name == "device_status":
                result_lines.append(
                    f"- Device {result.get('model')} Android {result.get('android_version')}, "
                    f"battery {result.get('battery_percent')}%, volume {result.get('volume_percent')}%, "
                    f"flashlight {'on' if result.get('flashlight') else 'off'}."
                )
            elif name == "deny_sensitive_action":
                result_lines.append(f"- Refused: {result.get('reason')}")
            else:
                result_lines.append(f"- {name}: {json.dumps(result)}")

        if simple:
            spoken = self._jarvis_spoken(message, tool_trace)
            lines = [spoken]
            lines.extend(result_lines)
            return "\n".join(line for line in lines if line)

        spoken = self._jarvis_spoken(message, tool_trace)
        lines = [spoken, *result_lines]
        failed = [call["name"] for call in tool_trace if not call.get("ok")]
        if failed:
            lines.append("That step failed. I did not invent a result.")
        return "\n".join(line for line in lines if line)

    def _jarvis_spoken(self, message: str, tool_trace: list[dict[str, Any]]) -> str:
        scene = getattr(getattr(self.agent, "ctx", None), "scene", None)
        digest = scene.digest() if scene is not None else {}
        kind = digest.get("selected_kind") or "object"
        name = digest.get("selected_name") or kind
        names = [call.get("name") for call in tool_trace]
        results = [call.get("result") or {} for call in tool_trace]
        calc = next((item for item in results if item.get("result") is not None and "expression" in item), None)
        if "calculate" in names and calc is not None:
            return f"That's {calc.get('result')}."
        if "current_time" in names:
            last = next((item for item in results if item.get("human")), {})
            return f"It's {last.get('human')}."
        if "scaffold_project" in names:
            created = next((item for item in results if item.get("written") is not None), results[0] if results else {})
            kind = created.get("kind") or "project"
            run = next((item for item in results if item.get("stdout") or item.get("stderr")), None)
            extra = ""
            if run and (run.get("stdout") or run.get("stderr")):
                extra = f" I ran it: {(run.get('stdout') or run.get('stderr') or '').strip()[:180]}"
            return f"I created a {kind} project with working files. Open Coding Studio to edit, run, or preview.{extra}"
        if "run_python" in names:
            last = results[-1] or {}
            out = (last.get("stdout") or "").strip()
            err = (last.get("stderr") or "").strip()
            if last.get("state") == "TIMEOUT" or last.get("timed_out") or last.get("code") == 124:
                return f"The script timed out:\n{err or out or 'Execution timed out.'}"
            if last.get("code") not in (0, None):
                return f"The script failed:\n{err or out or 'unknown error'}"
            return f"Ran `{last.get('path') or 'script'}`.\n{out or '(no output)'}"
        if "read_webpage" in names or "read_article" in names:
            page = next((item for item in results if item.get("title") or item.get("error")), results[-1] if results else {})
            if page.get("status") not in {"ok", None} and page.get("error"):
                return page.get("error")
            summary = page.get("summary") or page.get("snippet") or ""
            return f"I opened {page.get('title') or 'the page'}. {summary}".strip()
        if "analyze_file" in names:
            return (results[-1] or {}).get("summary") or "I looked at the file."
        if "clear_memory" in names:
            return "I've cleared those memories."
        if "get_news" in names:
            payload = next((item for item in results if isinstance(item, dict) and ("source_kind" in item or "items" in item)), {}) or {}
            items = payload.get("items") or []
            status = str(payload.get("status") or "")
            if status == "no_new":
                return payload.get("message") or "No new trusted articles since the last refresh."
            if not items:
                if status == "unavailable" or payload.get("errors"):
                    return payload.get("message") or "Trusted news feeds are unavailable right now."
                return payload.get("message") or "No trusted headlines matched that request."
            lead = items[0]
            return (
                f"Here's what's standing out: {lead.get('title')}. "
                f"Reported by {lead.get('source') or 'a public source'}."
            )
        unsupported = next((item for item in results if item.get("status") == "unsupported"), None)
        if unsupported:
            return unsupported.get("message") or f"I can't edit that component on the {name}."
        if any(name in {"import_3d_asset", "display_3d_object", "run_scene_code"} for name in names):
            fallback = any(item.get("fallback") for item in results)
            extra = " External GLB was unavailable, so I used a procedural hologram." if fallback else ""
            return (
                f"Sure. Loading a {kind} into the 3D Workshop.{extra} "
                f"The {name} is ready — rotate, scale, or edit it in 3D Studio."
            )
        ops = [item.get("op") for item in results]
        if "scale" in ops:
            return f"Sure. Scaling the {name}. Done. Anything else?"
        if "rotate" in ops:
            return f"Done. Rotated the {name}. Anything else?"
        if "move" in ops or "place" in ops:
            return f"Done. I moved the {name}."
        if "style" in ops or "part" in ops:
            part = next((item.get("part") for item in results if item.get("part")), "component")
            return f"Got it. I'll modify the {part}. Done. The {part} has been updated."
        if "color" in ops or "material" in ops or "glow" in ops:
            return f"Done. Updated the look of the {name}. Anything else?"
        if "delete" in ops:
            return f"Done. I removed that from the workshop."
        if "duplicate" in ops:
            return f"Done. Duplicated the {name}."
        if "device_status" in names:
            last = results[-1] if results else {}
            model = last.get("model") or "device"
            version = last.get("android_version") or ""
            battery = last.get("battery_percent")
            volume = last.get("volume_percent")
            return (
                f"This {model} is on Android {version}, "
                f"battery {battery} percent, media volume {volume} percent."
            )
        if "device_control" in names or "open_settings" in names or "open_app" in names or "open_url" in names:
            last = results[-1] if results else {}
            return last.get("message") or last.get("reason") or "Done."
        if "search_3d_asset" in names and not any(item in names for item in ("import_3d_asset", "display_3d_object", "run_scene_code")):
            return "I looked for a 3D asset and will use a procedural hologram if nothing compatible is available."
        if "web_search" in names:
            return "Here is what I found."
        return f"Done. The {name} is ready. Anything else?"

    def _chat(self, message: str) -> str:
        lower = message.lower().strip()
        scene = getattr(getattr(self.agent, "ctx", None), "scene", None)
        digest = scene.digest() if scene is not None else {}
        if re.search(r"\b(anything else|what else|what next|continue)\b", lower):
            kind = digest.get("selected_kind")
            if kind:
                return (
                    f"The {kind} is still in the 3D Studio. "
                    "I can scale it, rotate it, recolor it, edit a part if the model exposes one, or load another object."
                )
            return "I'm ready. We can talk, search the web, read a file, write code, or create a hologram."
        if "help" in lower or lower.strip() in {"tools", "help tools"}:
            return (
                "I can chat, calculate, remember facts, search the web, read pages, "
                "create holograms, and build small web projects. Try `calculate 12 * 8`, "
                "`remember that owner is Agni`, or `create a hologram of Earth`."
            )
        return conversational_reply(message)
