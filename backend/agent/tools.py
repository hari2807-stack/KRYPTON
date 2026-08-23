from __future__ import annotations

import ast
import operator
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from urllib.parse import unquote

import httpx

from ..news import fetch_research

if TYPE_CHECKING:
    from .runtime import AgentContext


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]
    requires_approval: bool = False

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolError(Exception):
    pass


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        if name not in self._tools:
            raise ToolError(f"Unknown tool: {name}")
        return self._tools[name]

    def list(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.openai_schema() for tool in self._tools.values()]

    def run(self, name: str, arguments: dict[str, Any]) -> Any:
        tool = self.get(name)
        try:
            return tool.handler(**(arguments or {}))
        except TypeError as exc:
            raise ToolError(f"Invalid arguments for {name}: {exc}") from exc
        except Exception as exc:
            raise ToolError(f"{name} failed: {exc}") from exc


_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_node(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_node(node.left), _eval_node(node.right))
    raise ToolError("Expression is not a safe arithmetic formula")


def safe_calculate(expression: str) -> float:
    cleaned = expression.replace("^", "**").strip()
    if not cleaned:
        raise ToolError("Empty expression")
    tree = ast.parse(cleaned, mode="eval")
    return float(_eval_node(tree))


def default_tools(registry: ToolRegistry, ctx: AgentContext) -> None:
    def calculate(expression: str) -> dict[str, Any]:
        result = safe_calculate(expression)
        return {"expression": expression, "result": result}

    def current_time(timezone_name: str = "UTC") -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        return {
            "timezone": timezone_name or "UTC",
            "iso": now.isoformat(),
            "unix": int(now.timestamp()),
            "human": now.strftime("%A %d %B %Y %H:%M:%S UTC"),
        }

    def remember(key: str, value: str, category: str = "general") -> dict[str, Any]:
        stored = ctx.memory.remember(key, value, category)
        return {"status": "stored", **stored}

    def recall(key: str = "", query: str = "") -> dict[str, Any]:
        if key:
            fact = ctx.memory.recall(key)
            if not fact:
                return {"status": "missing", "key": key}
            return {"status": "found", "fact": fact}
        facts = ctx.memory.search_facts(query)
        return {"status": "search", "facts": facts}

    def forget(key: str) -> dict[str, Any]:
        deleted = ctx.memory.delete_fact(key)
        return {"status": "deleted" if deleted else "missing", "key": key}

    def list_memory() -> dict[str, Any]:
        return {"facts": ctx.memory.search_facts("", limit=50)}

    def plan_tasks(goal: str) -> dict[str, Any]:
        steps = [
            f"Clarify the outcome for: {goal}",
            "Identify constraints, inputs, and success criteria",
            "Break the work into the smallest verifiable steps",
            "Execute the first step and capture evidence",
            "Review, adjust, and continue until the goal is met",
        ]
        created = []
        for step in steps:
            created.append(ctx.memory.add_task(step, notes=goal, status="open"))
        return {"goal": goal, "steps": steps, "tasks": created}

    def list_workspace() -> dict[str, Any]:
        return {"files": ctx.workspace.list_tree()}

    def read_file(path: str) -> dict[str, Any]:
        return ctx.workspace.read_file(path)

    def write_file(path: str, content: str) -> dict[str, Any]:
        return ctx.workspace.write_file(path, content)

    def delete_file(path: str) -> dict[str, Any]:
        return ctx.workspace.delete_path(path)

    def web_search(query: str, limit: int = 5) -> dict[str, Any]:
        if not ctx.settings.search_enabled:
            return {"status": "disabled", "query": query, "results": []}
        limit = max(1, min(int(limit or 5), 8))
        url = "https://html.duckduckgo.com/html/"
        headers = {"User-Agent": "KRYPTON/1.0"}
        try:
            with httpx.Client(timeout=ctx.settings.request_timeout_seconds, follow_redirects=True, headers=headers) as client:
                response = client.post(url, data={"q": query})
                response.raise_for_status()
        except Exception as exc:
            return {"status": "error", "query": query, "error": str(exc), "results": []}

        titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', response.text, flags=re.I | re.S)
        links = re.findall(r'class="result__a"[^>]*href="([^"]+)"', response.text, flags=re.I)
        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</(?:a|td)>', response.text, flags=re.I | re.S)

        def strip_tags(text: str) -> str:
            clean = re.sub(r"<[^>]+>", " ", text)
            return re.sub(r"\s+", " ", clean).strip()

        def unwrap(href: str) -> str:
            match = re.search(r"uddg=([^&]+)", href)
            if not match:
                return href
            return unquote(match.group(1))

        results = []
        for index in range(min(limit, len(titles), len(links))):
            results.append(
                {
                    "title": strip_tags(titles[index]),
                    "url": unwrap(links[index]),
                    "snippet": strip_tags(snippets[index]) if index < len(snippets) else "",
                }
            )
        return {"status": "ok", "query": query, "results": results}

    def get_news(query: str = "artificial intelligence", limit: int = 5) -> dict[str, Any]:
        data = fetch_research(query, timeout=ctx.settings.request_timeout_seconds)
        items = data.get("items") or []
        limit = max(1, min(int(limit or 5), 10))
        return {
            "query": query,
            "status": data.get("status", "ok"),
            "items": items[:limit],
            "count": len(items[:limit]),
            "errors": data.get("errors", []),
        }

    def display_3d_object(name: str, category: str = "model", scale: float = 1.0, color: str = "#5fe0a5") -> dict[str, Any]:
        clean_name = (name or "object").strip().lower()
        return {
            "status": "displayed",
            "name": clean_name,
            "category": category or "model",
            "scale": scale,
            "color": color,
            "rendered_in": "3D Workspace / Signal",
        }

    registry.register(
        ToolSpec(
            name="get_news",
            description="Fetch latest news headlines, sources, dates, and summaries for a topic or query.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "News topic or search term"},
                    "limit": {"type": "integer", "description": "Maximum number of news items (1-10)"},
                },
                "required": ["query"],
            },
            handler=get_news,
        )
    )
    registry.register(
        ToolSpec(
            name="display_3d_object",
            description="Request or display a 3D object/model or procedural shape in the 3D workspace.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Name or type of 3D object (e.g. train, robot, cube, sphere, car, tree, building)"},
                    "category": {"type": "string", "description": "Category or kind of model"},
                    "scale": {"type": "number", "description": "Scale of the object"},
                    "color": {"type": "string", "description": "Hex color code"},
                },
                "required": ["name"],
            },
            handler=display_3d_object,
        )
    )
    registry.register(
        ToolSpec(
            name="calculate",
            description="Evaluate a safe arithmetic expression. Supports + - * / // % ** and parentheses.",
            parameters={
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
            handler=calculate,
        )
    )
    registry.register(
        ToolSpec(
            name="current_time",
            description="Return the current UTC time.",
            parameters={
                "type": "object",
                "properties": {"timezone_name": {"type": "string"}},
            },
            handler=current_time,
        )
    )
    registry.register(
        ToolSpec(
            name="remember",
            description="Store a long-term memory fact as a key/value pair.",
            parameters={
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "value": {"type": "string"},
                    "category": {"type": "string"},
                },
                "required": ["key", "value"],
            },
            handler=remember,
        )
    )
    registry.register(
        ToolSpec(
            name="recall",
            description="Recall a stored fact by key, or search memory if only query is provided.",
            parameters={
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "query": {"type": "string"},
                },
            },
            handler=recall,
        )
    )
    registry.register(
        ToolSpec(
            name="forget",
            description="Delete a stored memory fact by key.",
            parameters={
                "type": "object",
                "properties": {"key": {"type": "string"}},
                "required": ["key"],
            },
            handler=forget,
        )
    )
    registry.register(
        ToolSpec(
            name="list_memory",
            description="List stored long-term memory facts.",
            parameters={"type": "object", "properties": {}},
            handler=list_memory,
        )
    )
    registry.register(
        ToolSpec(
            name="plan_tasks",
            description="Turn a goal into a short executable task plan.",
            parameters={
                "type": "object",
                "properties": {"goal": {"type": "string"}},
                "required": ["goal"],
            },
            handler=plan_tasks,
        )
    )
    registry.register(
        ToolSpec(
            name="web_search",
            description="Search the public web and return titles, URLs, and snippets.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                },
                "required": ["query"],
            },
            handler=web_search,
        )
    )
    registry.register(
        ToolSpec(
            name="list_workspace",
            description="List files in the personal coding workspace.",
            parameters={"type": "object", "properties": {}},
            handler=list_workspace,
        )
    )
    registry.register(
        ToolSpec(
            name="read_file",
            description="Read a text file from the personal workspace.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=read_file,
        )
    )
    registry.register(
        ToolSpec(
            name="write_file",
            description="Write a text file in the personal workspace. Requires user approval.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
            handler=write_file,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="delete_file",
            description="Delete a workspace file or empty folder. Requires user approval.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=delete_file,
            requires_approval=True,
        )
    )
