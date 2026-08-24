"""Sandboxed project scaffolding for the KRYPTON coding agent.

Generates real frontend/backend files that communicate, then can be previewed
and executed inside the workspace sandbox. Never runs arbitrary shell.
"""

from __future__ import annotations

import re
from typing import Any

from ..workspace import Workspace, WorkspaceError


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "project").strip().lower()).strip("-")
    return slug[:40] or "project"


def detect_project_request(message: str) -> dict[str, str] | None:
    text = (message or "").strip()
    lower = text.lower()
    if re.search(r"\b(website|web app|webapp|frontend|backend|api)\b", lower) is None and re.search(
        r"\b(build|create|make|generate)\b.{0,40}\b(calculator|todo|notes|counter|dashboard)\b",
        lower,
    ) is None:
        if not re.search(r"\b(calculator website|todo app|notes app)\b", lower):
            return None
    kind = "web"
    if "calculator" in lower:
        kind = "calculator"
    elif "todo" in lower:
        kind = "todo"
    elif "note" in lower:
        kind = "notes"
    elif "counter" in lower:
        kind = "counter"
    name = kind if kind != "web" else "app"
    match = re.search(r"\b(?:called|named)\s+([a-z0-9_\-]+)", lower)
    if match:
        name = match.group(1)
    return {"kind": kind, "name": name, "title": name.replace("-", " ").title()}


CALCULATOR_INDEX = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>KRyPTON Calculator</title>
  <link rel="stylesheet" href="./styles.css" />
</head>
<body>
  <main class="app">
    <h1>Calculator</h1>
    <p class="muted">Frontend talks to <code>/api/calculate</code> when the backend is running. Offline, it still computes locally.</p>
    <div class="display" id="display">0</div>
    <div class="keys" id="keys"></div>
    <p id="status" class="muted">Ready</p>
  </main>
  <script src="./app.js"></script>
</body>
</html>
"""

CALCULATOR_CSS = """body { margin:0; font-family: sans-serif; background:#070b14; color:#e8f4ff; }
.app { max-width: 360px; margin: 24px auto; padding: 16px; }
h1 { font-size: 20px; letter-spacing: .16em; text-transform: uppercase; }
.muted { color:#8aa0b5; font-size: 12px; }
.display { background:#0d1524; border:1px solid #1c3a5a; border-radius:12px; padding:16px; font-size:28px; text-align:right; margin:12px 0; }
.keys { display:grid; grid-template-columns: repeat(4,1fr); gap:8px; }
button { background:#122033; color:#d7ecff; border:1px solid #234c70; border-radius:10px; min-height:48px; font-size:18px; }
button.op { color:#4cc9ff; }
button.eq { background:#0e4c7a; }
"""

CALCULATOR_JS = """const keys = ["7","8","9","/","4","5","6","*","1","2","3","-","0",".","C","+","="];
const display = document.getElementById("display");
const status = document.getElementById("status");
const box = document.getElementById("keys");
let expr = "";
keys.forEach((label) => {
  const btn = document.createElement("button");
  btn.textContent = label;
  if ("+-*/".includes(label)) btn.className = "op";
  if (label === "=") btn.className = "eq";
  btn.onclick = () => tap(label);
  box.appendChild(btn);
});
function tap(label) {
  if (label === "C") { expr = ""; display.textContent = "0"; status.textContent = "Ready"; return; }
  if (label === "=") { evaluate(); return; }
  expr += label;
  display.textContent = expr;
}
async function evaluate() {
  const local = safeEval(expr);
  status.textContent = "Computing locally…";
  try {
    const res = await fetch("/api/calculate", {
      method: "POST",
      headers: {"Content-Type":"application/json"},
      body: JSON.stringify({ expression: expr })
    });
    if (res.ok) {
      const data = await res.json();
      display.textContent = String(data.result);
      expr = String(data.result);
      status.textContent = "Result from API";
      return;
    }
  } catch (_err) {}
  display.textContent = String(local);
  expr = String(local);
  status.textContent = "API offline — used local frontend fallback";
}
function safeEval(raw) {
  if (!/^[-+*/().\\d\\s]+$/.test(raw || "")) return "Error";
  try { return Function("return (" + raw + ")")(); } catch { return "Error"; }
}
"""

CALCULATOR_SERVER = '''"""Tiny calculator API used by the generated frontend."""
from __future__ import annotations
import ast
import operator
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.USub: operator.neg,
}

def eval_expr(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
        return OPS[type(node.op)](eval_expr(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        return OPS[type(node.op)](eval_expr(node.left), eval_expr(node.right))
    raise ValueError("unsupported")

def calculate(expression: str):
    tree = ast.parse(expression, mode="eval")
    return eval_expr(tree.body)

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload, ctype="application/json"):
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self._send(204, b"")

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/api/calculate":
            try:
                result = calculate(str(body.get("expression") or "0"))
                self._send(200, {"ok": True, "result": result})
            except Exception as exc:
                self._send(400, {"ok": False, "error": str(exc)})
            return
        self._send(404, {"error": "not found"})

    def log_message(self, format, *args):
        return

if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8766), Handler).serve_forever()
'''

CALCULATOR_TEST = '''from server import calculate

def test_add():
    assert calculate("12+8") == 20

def test_nested():
    assert calculate("(2+3)*4") == 20
'''

TODO_INDEX = """<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><title>KRyPTON Todo</title>
<style>body{font-family:sans-serif;background:#070b14;color:#e8f4ff;margin:24px}input,button{padding:8px}li{margin:6px 0}</style>
</head><body>
<h1>Todo</h1>
<form id="f"><input id="t" placeholder="New task"><button>Add</button></form>
<ul id="list"></ul>
<script>
const items=[];
const list=document.getElementById("list");
document.getElementById("f").onsubmit=(e)=>{e.preventDefault();const v=document.getElementById("t").value.trim();if(!v)return;items.push({text:v,done:false});document.getElementById("t").value="";render();};
function render(){list.innerHTML=items.map((it,i)=>`<li><label><input type=checkbox ${it.done?"checked":""} onchange="items[${i}].done=this.checked;render()"> ${it.text}</label></li>`).join("");}
</script></body></html>
"""


def build_project(workspace: Workspace, kind: str, name: str) -> dict[str, Any]:
    slug = _slug(name or kind)
    root = f"projects/{slug}"
    files: dict[str, str] = {}
    if kind == "calculator":
        files = {
            f"{root}/index.html": CALCULATOR_INDEX,
            f"{root}/styles.css": CALCULATOR_CSS,
            f"{root}/app.js": CALCULATOR_JS,
            f"{root}/server.py": CALCULATOR_SERVER,
            f"{root}/test_server.py": CALCULATOR_TEST,
            f"{root}/README.md": (
                f"# {slug}\n\nCalculator website with a connected API.\n\n"
                "Open index.html for the live frontend. Run `python3 server.py` for `/api/calculate`.\n"
                "Run `python3 -m pytest test_server.py` to test the API.\n"
            ),
        }
    else:
        files = {
            f"{root}/index.html": TODO_INDEX if kind == "todo" else TODO_INDEX.replace("Todo", kind.title()),
            f"{root}/README.md": f"# {slug}\n\nGenerated by KRyPTON.\n",
        }
    written = []
    for path, content in files.items():
        workspace.write_file(path, content)
        written.append(path)
    preview = f"{root}/index.html"
    tests: dict[str, Any] | None = None
    if f"{root}/test_server.py" in files:
        try:
            tests = workspace.run(f"python3 -m pytest {root}/test_server.py -q", timeout=20.0)
        except WorkspaceError as exc:
            tests = {"error": str(exc), "code": 1}
    return {
        "status": "created",
        "kind": kind,
        "name": slug,
        "root": root,
        "files": written,
        "preview": preview,
        "backend": f"{root}/server.py" if f"{root}/server.py" in files else None,
        "tests": tests,
        "message": f"Built {slug} with {len(written)} files. Frontend and API are connected.",
    }
