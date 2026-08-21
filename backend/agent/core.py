from __future__ import annotations

import json
import re
from typing import Any

from .llm import LLMClient, LLMError
from .runtime import AgentContext
from .tools import ToolError


SYSTEM_PROMPT = """You are KRYPTON, a precise local-first AI agent.
Use tools when they improve correctness: math, time, memory, planning, and web search.
Remember durable user facts with the remember tool.
If a tool fails, explain the error and continue with the best available answer.
Keep replies concise, structured, and actionable.
"""


class KryptonAgent:
    def __init__(self, ctx: AgentContext) -> None:
        self.ctx = ctx
        self.llm = LLMClient(ctx.settings)

    def run(self, session_id: str, user_message: str) -> dict[str, Any]:
        session = self.ctx.memory.get_or_create_session(session_id)
        self.ctx.memory.add_message(session["id"], "user", user_message)
        try:
            if self.llm.available:
                result = self._run_llm(session["id"], user_message)
            else:
                result = self._run_local(user_message)
        except Exception as exc:
            result = {
                "reply": f"KRYPTON hit an unexpected error: {exc}",
                "mode": "error",
                "tool_calls": [],
                "error": str(exc),
            }
        stored = self.ctx.memory.add_message(
            session["id"],
            "assistant",
            result["reply"],
            meta={"mode": result.get("mode"), "tool_calls": result.get("tool_calls", [])},
        )
        session = self.ctx.memory.get_or_create_session(session["id"])
        try:
            self.ctx.memory.log_activity(
                "chat",
                user_message[:80],
                result["reply"][:240],
                ok=result.get("mode") != "error",
            )
        except Exception:
            pass
        return {
            "session": session,
            "message": stored,
            "reply": result["reply"],
            "mode": result.get("mode", "local"),
            "tool_calls": result.get("tool_calls", []),
            "error": result.get("error"),
        }

    def _run_llm(self, session_id: str, user_message: str) -> dict[str, Any]:
        history = self.ctx.memory.get_messages(session_id)
        messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for item in history[-20:]:
            if item["role"] in {"user", "assistant"}:
                messages.append({"role": item["role"], "content": item["content"]})
        if not messages or messages[-1].get("content") != user_message:
            messages.append({"role": "user", "content": user_message})

        tool_trace: list[dict[str, Any]] = []
        last_error = None
        for _ in range(self.ctx.settings.max_tool_rounds):
            try:
                response = self.llm.chat(messages, self.ctx.tools.schemas())
            except LLMError as exc:
                last_error = str(exc)
                break
            tool_calls = response.get("tool_calls") or []
            content = (response.get("content") or "").strip()
            if not tool_calls:
                return {
                    "reply": content or "I have no additional output.",
                    "mode": "llm",
                    "tool_calls": tool_trace,
                }
            messages.append(
                {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": tool_calls,
                }
            )
            for call in tool_calls:
                function = call.get("function") or {}
                name = function.get("name") or ""
                raw_args = function.get("arguments") or "{}"
                try:
                    arguments = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
                except json.JSONDecodeError:
                    arguments = {}
                executed = self._execute_tool(name, arguments)
                tool_trace.append(executed)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or name,
                        "content": json.dumps(executed["result"]),
                    }
                )
        fallback = self._run_local(user_message)
        fallback["mode"] = "local_fallback"
        fallback["tool_calls"] = tool_trace + fallback.get("tool_calls", [])
        if last_error:
            fallback["error"] = last_error
            fallback["reply"] = f"{fallback['reply']}\n\n(LLM unavailable: {last_error})"
        return fallback

    def _execute_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        try:
            result = self.ctx.tools.run(name, arguments or {})
            executed = {"name": name, "arguments": arguments, "ok": True, "result": result}
        except ToolError as exc:
            executed = {"name": name, "arguments": arguments, "ok": False, "result": {"error": str(exc)}}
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

    def _run_local(self, user_message: str) -> dict[str, Any]:
        plan = LocalReasoner(self).plan(user_message)
        tool_trace: list[dict[str, Any]] = []
        observations: list[str] = []
        for step in plan["steps"]:
            executed = self._execute_tool(step["name"], step.get("arguments") or {})
            tool_trace.append(executed)
            observations.append(json.dumps(executed["result"], ensure_ascii=True))
        reply = LocalReasoner(self).compose(user_message, plan, tool_trace)
        return {"reply": reply, "mode": "local", "tool_calls": tool_trace}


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

        if has_word("search") or "look up" in lower or "find online" in lower or "web search" in lower:
            query = re.sub(
                r"^(please\s+)?(search|look up|find online|web search)\s+(for\s+)?",
                "",
                text,
                flags=re.I,
            )
            steps.append({"name": "web_search", "arguments": {"query": query or text}})

        return {"intent": "tools" if steps else "chat", "steps": steps}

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
                files = ", ".join(item["path"] for item in (result.get("files") or [])[:12])
                lines.append(f"- Workspace files: {files or '(empty)'}")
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

        if re.search(r"\b(hello|hi|hey)\b", lower) or "who are you" in lower:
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
