from __future__ import annotations

import json
import re
import time
from typing import Any, Callable

from .events import make_event, redact, summarize_tool
from .llm import LLMClient, LLMError
from .runtime import AgentContext
from .runs import ACTIVE_STATUSES, run_state_for
from .tools import ToolError


SYSTEM_PROMPT = """You are KRYPTON, a precise local-first AI agent.
Work in a loop: understand intent, plan, select tools, execute, observe, then continue or verify.
Use tools when they improve correctness: math, time, memory, planning, workspace files, and web search.
write_file and delete_file change the user's machine and will pause for approval.
Remember durable user facts with the remember tool.
If a tool fails, explain the error and continue with the best available answer.
Keep replies concise, structured, and actionable.
"""


class KryptonAgent:
    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx
        self.llm = LLMClient(ctx.settings)
        self._on_event: Callable[[dict[str, Any]], None] | None = None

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

    def _set_status(self, execution: dict[str, Any], status: str, persist: bool = False) -> None:
        execution["status"] = status
        execution["run_state"] = run_state_for(status)
        self._run_state = execution["run_state"]
        if persist:
            self.ctx.memory.save_execution(execution)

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

    def run(self, session_id: str, user_message: str, on_event: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
        self._on_event = on_event
        session = self.ctx.memory.get_or_create_session(session_id)
        self.ctx.memory.add_message(session["id"], "user", user_message)
        execution = self.ctx.memory.save_execution(
            {
                "session_id": session["id"],
                "status": "queued",
                "run_state": "queued",
                "intent": "",
                "plan": [],
                "steps": [],
                "pending": None,
                "resume": None,
                "reply": "",
            }
        )
        self.ctx.runs.attach(execution["id"], on_event)
        self._execution_id = execution["id"]
        self._set_status(execution, "planning", persist=True)
        self._emit("execution_started", execution_id=execution["id"], session_id=session["id"], run_state="running")
        self._emit("thinking", message="Understanding request", execution_id=execution["id"])
        try:
            if self._cancel_requested(execution):
                result = self._stop_cancelled(execution, [])
            elif self.llm.available:
                result = self._run_llm(session["id"], user_message, execution)
            else:
                result = self._run_local(user_message, execution)
        except Exception as exc:
            result = {
                "reply": f"KRYPTON hit an unexpected error: {exc}",
                "mode": "error",
                "tool_calls": [],
                "error": str(exc),
                "execution": execution,
            }
            self._set_status(execution, "error")
            execution["reply"] = result["reply"]
            self._emit("error", message=str(exc), execution_id=execution.get("id"))
        execution = result.get("execution") or execution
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
        return {
            "session": session,
            "message": stored,
            "reply": result["reply"],
            "mode": result.get("mode", "local"),
            "tool_calls": result.get("tool_calls", []),
            "error": result.get("error"),
            "execution": execution,
        }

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
            if spec and spec.requires_approval:
                execution["pending"] = {"name": name, "arguments": arguments}
                resume = execution.get("resume") or {}
                resume["user_message"] = resume.get("user_message") or ""
                execution["resume"] = resume
                execution["reply"] = f"Approval required to run `{name}` on {arguments.get('path', 'the workspace')}."
                self._set_status(execution, "awaiting_approval", persist=True)
                self._emit(
                    "approval_required",
                    tool=name,
                    arguments=redact(arguments),
                    message=execution["reply"],
                    execution_id=execution.get("id"),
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
            execution["pending"] = None
            self._set_status(execution, "complete")
            execution["reply"] = f"Declined `{pending['name']}` on {pending.get('arguments', {}).get('path', 'workspace')}."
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
        executed = self._execute_tool(pending["name"], pending.get("arguments") or {})
        execution["steps"].append({"stage": "execute", **executed, "status": "done" if executed["ok"] else "failed"})
        execution["pending"] = None
        remaining = resume.get("remaining") or []
        messages = resume.get("messages")
        prior = [item for item in execution["steps"] if item.get("name") and "result" in item]
        self._emit(
            "observation",
            tool=pending["name"],
            ok=executed["ok"],
            summary=summarize_tool(pending["name"], executed["result"], executed["ok"]),
        )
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

    def _run_llm(self, session_id: str, user_message: str, execution: dict[str, Any]) -> dict[str, Any]:
        history = self.ctx.memory.get_messages(session_id)
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for item in history[-20:]:
            if item["role"] in {"user", "assistant"}:
                messages.append({"role": item["role"], "content": item["content"]})
        if not messages or messages[-1].get("content") != user_message:
            messages.append({"role": "user", "content": user_message})
        execution["intent"] = "llm-reason"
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
            self._emit("processing", status="processing", message="Consulting the language model")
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
                last_error = str(exc)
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
                spec = None
                try:
                    spec = self.ctx.tools.get(name)
                except ToolError:
                    spec = None
                if spec and spec.requires_approval:
                    self._set_status(execution, "awaiting_approval")
                    execution["pending"] = {"name": name, "arguments": arguments, "call_id": call.get("id") or name}
                    execution["resume"] = {"kind": "llm", "messages": messages, "user_message": user_message, "mode": "llm"}
                    execution["reply"] = f"Approval required to run `{name}` on {arguments.get('path', 'the workspace')}."
                    self._emit(
                        "approval_required",
                        tool=name,
                        arguments=redact(arguments),
                        message=execution["reply"],
                        execution_id=execution.get("id"),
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
                self._emit(
                    "observation",
                    tool=name,
                    ok=executed["ok"],
                    summary=summarize_tool(name, executed["result"], executed["ok"]),
                )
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
            fallback["reply"] = f"{fallback['reply']}\n\n(LLM unavailable: {last_error})"
        return fallback

    def _execute_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if self._cancel_requested({"id": getattr(self, "_execution_id", "")}):
            return {"name": name, "arguments": arguments, "ok": False, "result": {"error": "cancelled"}}
        started = time.time()
        self._emit("tool_started", tool=name, arguments=redact(arguments or {}), status="running")
        self._emit("tool_progress", tool=name, status="running", message=f"Running `{name}`")
        try:
            result = self.ctx.tools.run(name, arguments or {})
            executed = {"name": name, "arguments": arguments, "ok": True, "result": result}
        except ToolError as exc:
            executed = {"name": name, "arguments": arguments, "ok": False, "result": {"error": str(exc)}}
        duration_ms = int((time.time() - started) * 1000)
        executed["duration_ms"] = duration_ms
        summary = summarize_tool(name, executed["result"], executed["ok"])
        if executed["ok"]:
            self._emit("tool_completed", tool=name, status="success", ok=True, summary=summary, duration_ms=duration_ms)
        else:
            reason = str((executed["result"] or {}).get("error") or "Tool failed")
            self._emit("error", tool=name, status="failed", ok=False, reason=reason, summary=summary, duration_ms=duration_ms)
            self._emit("tool_completed", tool=name, status="failed", ok=False, reason=reason, summary=summary, duration_ms=duration_ms)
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

    def _run_local(self, user_message: str, execution: dict[str, Any]) -> dict[str, Any]:
        plan = LocalReasoner(self).plan(user_message)
        execution["intent"] = plan.get("intent") or "chat"
        execution["plan"] = [{"name": step["name"], "arguments": step.get("arguments") or {}} for step in plan["steps"]]
        self._emit("planning", intent=execution["intent"], plan=execution["plan"], status="planning")
        self._set_status(execution, "executing")
        execution["resume"] = {"kind": "local", "user_message": user_message, "mode": "local"}
        execution["steps"].append({"stage": "intent", "intent": execution["intent"]})
        execution["steps"].append({"stage": "plan", "plan": execution["plan"]})
        return self._finish_local(user_message, execution, plan["steps"], [])

    def _finish_local(
        self,
        user_message: str,
        execution: dict[str, Any],
        steps: list[dict[str, Any]],
        tool_trace: list[dict[str, Any]],
    ) -> dict[str, Any]:
        reasoner = LocalReasoner(self)
        remaining = list(steps)
        while remaining:
            if self._cancel_requested(execution):
                return self._stop_cancelled(execution, tool_trace)
            step = remaining.pop(0)
            name = step["name"]
            arguments = step.get("arguments") or {}
            spec = None
            try:
                spec = self.ctx.tools.get(name)
            except ToolError:
                spec = None
            if spec and spec.requires_approval:
                self._set_status(execution, "awaiting_approval")
                execution["pending"] = {"name": name, "arguments": arguments}
                execution["resume"] = {
                    "kind": "local",
                    "remaining": remaining,
                    "user_message": user_message,
                    "mode": "local",
                }
                execution["reply"] = f"Approval required to run `{name}` on {arguments.get('path', 'the workspace')}."
                self._emit(
                    "approval_required",
                    tool=name,
                    arguments=redact(arguments),
                    message=execution["reply"],
                    execution_id=execution.get("id"),
                )
                return {
                    "reply": execution["reply"],
                    "mode": "local",
                    "tool_calls": tool_trace,
                    "execution": execution,
                }
            executed = self._execute_tool(name, arguments)
            tool_trace.append(executed)
            execution["steps"].append({"stage": "observe", **executed, "status": "done" if executed["ok"] else "failed"})
            self._emit(
                "observation",
                tool=name,
                ok=executed["ok"],
                summary=summarize_tool(name, executed["result"], executed["ok"]),
            )
            extra = reasoner.follow_up(user_message, tool_trace)
            for item in extra:
                sig = (item["name"], json.dumps(item.get("arguments") or {}, sort_keys=True))
                seen = {(s["name"], json.dumps(s.get("arguments") or {}, sort_keys=True)) for s in remaining}
                seen |= {(t.get("name"), json.dumps(t.get("arguments") or {}, sort_keys=True)) for t in tool_trace}
                if sig not in seen:
                    remaining.append(item)
        self._set_status(execution, "verifying")
        self._emit("verification", status="verifying", message="Checking tool results")
        reply = reasoner.compose(user_message, {"intent": execution["intent"], "steps": execution["plan"]}, tool_trace)
        execution["reply"] = reply
        self._set_status(execution, "complete")
        execution["steps"].append({"stage": "verify", "status": "complete"})
        return {"reply": reply, "mode": "local", "tool_calls": tool_trace, "execution": execution}


class LocalReasoner:
    """Deterministic tool-using reasoner used when no LLM key is configured."""

    def __init__(self, agent: KryptonAgent) -> None:
        self.agent = agent

    def plan(self, message: str) -> dict[str, Any]:
        text = message.strip()
        lower = text.lower()
        steps: list[dict[str, Any]] = []

        def has_word(*words: str) -> bool:
            return any(re.search(rf"\b{re.escape(word)}\b", lower) for word in words)

        remember_match = re.search(
            r"(?:remember|store|save)(?:\s+that)?\s+(.+?)\s+(?:is|:)\s+(.+?)(?:\.|$)",
            text,
            flags=re.I,
        )
        stored = False
        if remember_match and not re.search(r"\b(what|recall|did i)\b", lower):
            steps.append(
                {
                    "name": "remember",
                    "arguments": {
                        "key": remember_match.group(1).strip(" '\"."),
                        "value": remember_match.group(2).strip(" '\"."),
                    },
                }
            )
            stored = True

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

        if "list memory" in lower or "show memory" in lower or "what do you know" in lower:
            steps.append({"name": "list_memory", "arguments": {}})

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

        if has_word("search") or "look up" in lower or "find online" in lower or "web search" in lower:
            query = re.sub(
                r"^(please\s+)?(search|look up|find online|web search)\s+(for\s+)?",
                "",
                text,
                flags=re.I,
            )
            steps.append({"name": "web_search", "arguments": {"query": query or text}})

        return {"intent": "tools" if steps else "chat", "steps": steps}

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
        return extra

    def compose(self, message: str, plan: dict[str, Any], tool_trace: list[dict[str, Any]]) -> str:
        lower = message.lower()
        if not tool_trace:
            return self._chat(message)

        lines = ["KRYPTON local reasoner used tools to answer."]
        for call in tool_trace:
            name = call["name"]
            result = call["result"]
            if not call["ok"]:
                lines.append(f"- {name} error: {result.get('error')}")
                continue
            if name == "calculate":
                lines.append(f"- Result: {result['expression']} = {result['result']}")
            elif name == "current_time":
                lines.append(f"- Current time: {result['human']}")
            elif name == "remember":
                lines.append(f"- Stored memory `{result['key']}` = {result['value']}")
            elif name == "recall":
                if result.get("status") == "found":
                    fact = result["fact"]
                    lines.append(f"- Recalled `{fact['key']}` = {fact['value']}")
                elif result.get("facts"):
                    facts = "; ".join(f"{item['key']}={item['value']}" for item in result["facts"])
                    lines.append(f"- Memory search: {facts}")
                else:
                    lines.append("- No matching memory found.")
            elif name == "forget":
                lines.append(f"- Forget `{result['key']}`: {result['status']}")
            elif name == "list_memory":
                facts = result.get("facts") or []
                if not facts:
                    lines.append("- Memory is empty.")
                else:
                    rendered = ", ".join(f"{item['key']}={item['value']}" for item in facts)
                    lines.append(f"- Known facts: {rendered}")
            elif name == "plan_tasks":
                numbered = "\n".join(f"  {i}. {step}" for i, step in enumerate(result["steps"], 1))
                lines.append(f"- Plan for {result['goal']}:\n{numbered}")
            elif name == "list_workspace":
                file_names = [item["path"] for item in (result.get("files") or []) if item.get("kind") == "file"][:12]
                lines.append(f"- Workspace files: {', '.join(file_names) or '(empty)'}")
            elif name == "read_file":
                lines.append(f"- Read `{result.get('path')}` ({len(result.get('content') or '')} chars)")
            elif name == "write_file":
                lines.append(f"- Wrote `{result.get('path')}`")
            elif name == "delete_file":
                lines.append(f"- Deleted `{result.get('deleted') or result.get('path')}`")
            elif name == "web_search":
                if result.get("status") != "ok" or not result.get("results"):
                    error = result.get("error") or "no results"
                    lines.append(f"- Web search unavailable ({error}).")
                else:
                    lines.append("- Web results:")
                    for item in result["results"][:5]:
                        lines.append(f"  • {item['title']} — {item['url']}")
            else:
                lines.append(f"- {name}: {json.dumps(result)}")

        if re.match(r"^(hello|hi|hey)\b", lower) or "who are you" in lower:
            lines.insert(0, "I am KRYPTON, your local-first AI agent.")
        return "\n".join(lines)

    def _chat(self, message: str) -> str:
        lower = message.lower().strip()
        if re.search(r"\b(hello|hi|hey)\b", lower):
            return (
                "Hello. I am KRYPTON, a local-first AI agent. "
                "I can calculate, remember facts, plan tasks, check the time, and search the web."
            )
        if "who are you" in lower or "what are you" in lower:
            return (
                "I am KRYPTON. I run as a FastAPI agent with tools and SQLite memory. "
                "Connect an OpenAI-compatible API key for full LLM reasoning, or keep using the local reasoner."
            )
        if "help" in lower or "tools" in lower:
            names = ", ".join(tool.name for tool in self.agent.ctx.tools.list())
            return f"Available tools: {names}. Try `calculate 12 * 8`, `remember that owner is Agni`, or `what time is it`."
        return (
            "I understood your message but did not need a tool. "
            "Ask me to calculate, remember something, recall a fact, plan a goal, or search the web."
        )
