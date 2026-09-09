"""Generate coherent frontend/backend starter projects in the workspace."""

from __future__ import annotations

import re
from typing import Any


def detect_project_kind(message: str) -> str | None:
    lower = (message or "").lower()
    if re.search(r"\b(hologram|holographic|3d)\b", lower):
        return None
    if re.search(r"\b(landing page|landing)\b", lower):
        return "landing"
    if re.search(r"\bportfolio\b", lower):
        return "portfolio"
    if re.search(r"\bdashboard\b", lower):
        return "dashboard"
    pythonish = bool(re.search(r"\b(python|phyton)\b", lower))
    if re.search(r"\bcalculator\b", lower) or re.search(r"\b(calc|calculator)\s+(bana|banao|banana)\b", lower):
        if pythonish and not re.search(r"\b(web|website|html|frontend)\b", lower):
            return "python_calculator"
        return "calculator"
    if pythonish and re.search(r"\b(calculating|calculator|calc)\b", lower) and not re.search(r"\b(web|website|html|frontend)\b", lower):
        return "python_calculator"
    if re.search(r"\b(web app|website|small web app|make this website interactive|make the website interactive|portfolio website)\b", lower):
        return "webapp"
    if re.search(r"\b(react|typescript|tsx)\b", lower) and re.search(r"\b(create|build|make|scaffold|project)\b", lower):
        return "typescript"
    if pythonish and re.search(r"\b(html|website|frontend)\b", lower):
        return "webapp"
    if re.search(r"\b(api|backend)\b", lower) and re.search(r"\b(create|build|make|generate|scaffold)\b", lower):
        return "api"
    if re.search(r"\b(sql|postgres|mysql|sqlite)\b", lower) and re.search(r"\b(create|query|schema|database)\b", lower):
        return "sql"
    if re.search(r"\b(bash|shell|zsh)\b", lower) and re.search(r"\b(script|create|write)\b", lower):
        return "shell"
    if re.search(r"\bjson\b", lower) and re.search(r"\b(create|config|schema)\b", lower):
        return "json"
    if re.search(r"\bdark mode\b", lower):
        return "dark_mode"
    return None


def _calculator() -> dict[str, str]:
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>KRYPTON Calculator</title>
  <link rel="stylesheet" href="styles.css" />
</head>
<body>
  <main class="shell">
    <h1>Calculator</h1>
    <input id="display" value="0" readonly />
    <div class="grid">
      <button data-op="clear">C</button>
      <button data-op="sign">±</button>
      <button data-op="mod">%</button>
      <button data-op="div">÷</button>
      <button data-num="7">7</button>
      <button data-num="8">8</button>
      <button data-num="9">9</button>
      <button data-op="mul">×</button>
      <button data-num="4">4</button>
      <button data-num="5">5</button>
      <button data-num="6">6</button>
      <button data-op="sub">−</button>
      <button data-num="1">1</button>
      <button data-num="2">2</button>
      <button data-num="3">3</button>
      <button data-op="add">+</button>
      <button data-num="0">0</button>
      <button data-op="dot">.</button>
      <button data-op="pow">^</button>
      <button data-op="eq">=</button>
    </div>
  </main>
  <script src="app.js"></script>
</body>
</html>
"""
    css = """body{margin:0;font-family:Arial,sans-serif;background:#070b12;color:#e8f6ff;display:grid;place-items:center;min-height:100vh}
.shell{width:min(360px,92vw);background:rgba(12,20,32,.92);border:1px solid #1d3a55;border-radius:20px;padding:20px;box-shadow:0 0 40px #123}
h1{margin:0 0 12px;font-size:18px;letter-spacing:.18em;text-transform:uppercase;color:#7ad7ff}
#display{width:100%;box-sizing:border-box;margin-bottom:12px;padding:16px;border-radius:12px;border:1px solid #245;background:#061018;color:#fff;font-size:28px;text-align:right}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}
button{min-height:48px;border:0;border-radius:12px;background:#132433;color:#e8f6ff;font-size:18px}
button[data-op]{background:#123a58;color:#7ad7ff}
.wide{grid-column:span 2}
"""
    js = """const display=document.getElementById("display");
let current="0", stored=null, op=null, fresh=false;
function show(){display.value=current}
function num(n){current=fresh||current==="0"?String(n):current+n;fresh=false;show()}
function apply(a,b,kind){
  if(kind==="add") return a+b;
  if(kind==="sub") return a-b;
  if(kind==="mul") return a*b;
  if(kind==="div"){ if(b===0) throw new Error("Cannot divide by zero"); return a/b; }
  if(kind==="pow") return Math.pow(a,b);
  if(kind==="mod") return a%b;
  return b;
}
function operate(next){
  const value=Number(current);
  try{
    if(stored==null){stored=value;}
    else if(op){stored=apply(stored,value,op);}
    current=String(stored);
    op=next==="eq"?null:next;
    fresh=true;
    show();
  }catch(err){
    current="Error"; stored=null; op=null; fresh=true; show();
  }
}
document.querySelector(".grid").addEventListener("click",(event)=>{
  const btn=event.target.closest("button"); if(!btn)return;
  if(btn.dataset.num!=null) return num(btn.dataset.num);
  const action=btn.dataset.op;
  if(action==="clear"){current="0";stored=null;op=null;fresh=false;show();return}
  if(action==="sign"){current=String(-Number(current)||0);show();return}
  if(action==="dot"){if(!current.includes(".")){current+=".";show()}return}
  operate(action);
});
"""
    api = """# Tiny calculator API scaffold. Run: python3 projects/calculator/api.py
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from urllib.parse import urlparse, parse_qs

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/calc":
            self.send_response(404); self.end_headers(); return
        q = parse_qs(parsed.query)
        expr = (q.get("expr") or ["0"])[0]
        allowed = set("0123456789+-*/(). ")
        if any(ch not in allowed for ch in expr):
            body = {"ok": False, "error": "unsupported expression"}
        else:
            try:
                body = {"ok": True, "result": eval(expr, {"__builtins__": {}}, {})}
            except Exception as exc:
                body = {"ok": False, "error": str(exc)}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8766), Handler).serve_forever()
"""
    return {
        "projects/calculator/index.html": html,
        "projects/calculator/styles.css": css,
        "projects/calculator/app.js": js,
        "projects/calculator/api.py": api,
        "projects/calculator/README.md": "# Calculator\n\nOpen `index.html` in the live preview. Optional API: `python3 api.py` then GET `/api/calc?expr=12*8`.\n",
    }


def _landing() -> dict[str, str]:
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>KRYPTON Pulse</title>
  <link rel="stylesheet" href="styles.css" />
</head>
<body>
  <header>
    <strong>PULSE</strong>
    <nav><a href="#product">Product</a><a href="#contact">Contact</a></nav>
  </header>
  <section class="hero">
    <p class="eyebrow">Personal intelligence</p>
    <h1>A quieter way to see the future.</h1>
    <p>KRYPTON keeps conversation, 3D, and code on your device until you choose otherwise.</p>
    <a class="cta" href="#contact">Request access</a>
  </section>
  <section id="product">
    <article><h2>Local first</h2><p>Works without a paid cloud key.</p></article>
    <article><h2>Holograms</h2><p>Create and edit 3D scenes in the studio.</p></article>
    <article><h2>Studio</h2><p>Generate frontend and API scaffolds together.</p></article>
  </section>
  <section id="contact">
    <form onsubmit="event.preventDefault(); document.getElementById('note').textContent='Thanks. We recorded the request locally.';">
      <input required placeholder="Email" />
      <button type="submit">Notify me</button>
      <p id="note"></p>
    </form>
  </section>
</body>
</html>
"""
    css = """body{margin:0;font-family:Arial,sans-serif;background:#070b12;color:#eaf6ff}
header,section{max-width:980px;margin:auto;padding:24px}
header{display:flex;justify-content:space-between;align-items:center}
nav a{color:#7ad7ff;margin-left:16px;text-decoration:none}
.hero{padding:72px 24px}
.eyebrow{letter-spacing:.2em;text-transform:uppercase;color:#7ad7ff}
h1{font-size:44px;line-height:1.1}
.cta{display:inline-block;margin-top:12px;padding:12px 18px;border-radius:999px;background:#12b6ff;color:#041018;text-decoration:none;font-weight:700}
#product{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px}
article{background:#101925;border:1px solid #244;border-radius:16px;padding:16px}
input,button{padding:10px 12px;border-radius:10px;border:1px solid #345;background:#0c1520;color:#fff}
"""
    return {
        "projects/landing/index.html": html,
        "projects/landing/styles.css": css,
        "projects/landing/app.js": "console.log('KRYPTON landing ready');",
        "projects/landing/README.md": "# Landing page\n\nPreview `index.html`.\n",
    }


def _portfolio() -> dict[str, str]:
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Portfolio</title>
  <link rel="stylesheet" href="styles.css" />
</head>
<body>
  <header>
    <h1>Alex Rivera</h1>
    <p>Product engineer · 3D · interfaces</p>
  </header>
  <section class="grid">
    <article><h2>Orbital UI</h2><p>A cinematic control surface for personal AI.</p></article>
    <article><h2>Signal Studio</h2><p>Procedural holograms with touch and hand control.</p></article>
    <article><h2>Local Cloud</h2><p>Frontend talking to a tiny local API.</p></article>
  </section>
</body>
</html>
"""
    css = """body{margin:0;background:#080d14;color:#eef7ff;font-family:Georgia,serif}
header,section{max-width:900px;margin:auto;padding:32px}
.grid{display:grid;gap:16px}
article{padding:20px;border:1px solid #2a4a66;border-radius:18px;background:linear-gradient(180deg,#101924,#0b121b)}
h1{font-size:48px;margin-bottom:0}
"""
    return {
        "projects/portfolio/index.html": html,
        "projects/portfolio/styles.css": css,
        "projects/portfolio/app.js": "",
        "projects/portfolio/README.md": "# Portfolio\n\nA simple personal site.\n",
    }


def _dashboard() -> dict[str, str]:
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Operations Dashboard</title>
  <link rel="stylesheet" href="styles.css" />
</head>
<body>
  <aside>
    <strong>NORTH</strong>
    <a href="#">Overview</a>
    <a href="#">Systems</a>
  </aside>
  <main>
    <h1>Overview</h1>
    <section class="cards">
      <article><p>Battery</p><b id="battery">87%</b></article>
      <article><p>Uptime</p><b>14h</b></article>
      <article><p>Jobs</p><b>3</b></article>
    </section>
    <canvas id="chart" width="640" height="180"></canvas>
  </main>
  <script src="app.js"></script>
</body>
</html>
"""
    css = """body{margin:0;display:grid;grid-template-columns:200px 1fr;min-height:100vh;background:#070b12;color:#e8f4ff;font-family:Arial,sans-serif}
aside{padding:20px;border-right:1px solid #1d3348;background:#0b131d}
aside a{display:block;color:#8ad7ff;margin:12px 0;text-decoration:none}
main{padding:24px}
.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
article{background:#101b27;border:1px solid #234;border-radius:14px;padding:16px}
b{font-size:28px}
canvas{width:100%;margin-top:20px;background:#0c151f;border-radius:12px}
"""
    js = """const ctx=document.getElementById("chart").getContext("2d");
ctx.strokeStyle="#5ce1ff"; ctx.beginPath();
[20,40,28,60,48,80,66].forEach((y,i)=>{const x=20+i*90; i?ctx.lineTo(x,160-y):ctx.moveTo(x,160-y)});
ctx.stroke();
"""
    api = """# Dashboard API scaffold. python3 projects/dashboard/api.py
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/api/status":
            self.send_response(404); self.end_headers(); return
        body = json.dumps({"battery": 87, "uptime_hours": 14, "jobs": 3}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8767), Handler).serve_forever()
"""
    return {
        "projects/dashboard/index.html": html,
        "projects/dashboard/styles.css": css,
        "projects/dashboard/app.js": js,
        "projects/dashboard/api.py": api,
        "projects/dashboard/README.md": "# Dashboard\n\nFrontend talks to `/api/status` when the local API is running.\n",
    }


def _webapp() -> dict[str, str]:
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Notes App</title>
  <link rel="stylesheet" href="styles.css" />
</head>
<body>
  <main>
    <h1>Notes</h1>
    <form id="form">
      <input id="title" placeholder="Title" required />
      <textarea id="body" placeholder="Write a note"></textarea>
      <button type="submit">Save locally</button>
    </form>
    <ul id="list"></ul>
  </main>
  <script src="app.js"></script>
</body>
</html>
"""
    css = """body{margin:0;background:#080d14;color:#eef7ff;font-family:Arial,sans-serif}
main{max-width:640px;margin:auto;padding:24px}
input,textarea,button{width:100%;box-sizing:border-box;margin:8px 0;padding:10px;border-radius:10px;border:1px solid #345;background:#101924;color:#fff}
button{background:#12b6ff;color:#041018;font-weight:700}
"""
    js = """const KEY="krypton.notes";
const list=document.getElementById("list");
function load(){return JSON.parse(localStorage.getItem(KEY)||"[]")}
function render(){list.innerHTML=load().map(n=>`<li><b>${n.title}</b><p>${n.body}</p></li>`).join("")}
document.getElementById("form").onsubmit=(e)=>{
  e.preventDefault();
  const notes=load();
  notes.unshift({title:title.value, body:body.value});
  localStorage.setItem(KEY, JSON.stringify(notes));
  title.value=""; body.value=""; render();
};
render();
"""
    api = """# Notes API scaffold with in-memory storage.
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

NOTES = []

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self._send(204, {})

    def do_GET(self):
        if self.path == "/api/notes":
            self._send(200, {"notes": NOTES})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        NOTES.insert(0, {"title": body.get("title") or "Untitled", "body": body.get("body") or ""})
        self._send(200, {"notes": NOTES})

if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8768), Handler).serve_forever()
"""
    return {
        "projects/webapp/index.html": html,
        "projects/webapp/styles.css": css,
        "projects/webapp/app.js": js,
        "projects/webapp/api.py": api,
        "projects/webapp/README.md": "# Notes web app\n\nFrontend stores notes locally. Optional API: `python3 api.py`.\n",
    }


def _api() -> dict[str, str]:
    server = """from http.server import BaseHTTPRequestHandler, HTTPServer
import json

ITEMS = [{"id": 1, "name": "alpha"}]

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self._send(204, {})

    def do_GET(self):
        if self.path in {"/api/health", "/health"}:
            self._send(200, {"status": "ok"})
        elif self.path == "/api/items":
            self._send(200, {"items": ITEMS})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/items":
            self._send(404, {"error": "not found"}); return
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        item = {"id": len(ITEMS) + 1, "name": body.get("name") or "item"}
        ITEMS.append(item)
        self._send(201, item)

if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8769), Handler).serve_forever()
"""
    frontend = """<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>API Console</title>
<style>body{font-family:Arial;background:#070b12;color:#e8f6ff;padding:24px}pre{background:#101924;padding:12px;border-radius:12px}</style>
</head>
<body>
<h1>API Console</h1>
<button id="load">Load /api/items</button>
<pre id="out">Ready</pre>
<script>
document.getElementById("load").onclick=async()=>{
  try{
    const res=await fetch("http://127.0.0.1:8769/api/items");
    out.textContent=JSON.stringify(await res.json(),null,2);
  }catch(err){out.textContent="API not running: "+err.message}
};
</script>
</body></html>
"""
    return {
        "projects/api/server.py": server,
        "projects/api/index.html": frontend,
        "projects/api/README.md": "# API scaffold\n\nRun `python3 server.py` then open the console. Routes: GET /api/health, GET /api/items, POST /api/items.\n",
    }


def _python_calculator() -> dict[str, str]:
    calc = '''"""Sandbox calculator. Run: python3 calc.py 12*8"""

from __future__ import annotations

import ast
import operator
import sys

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.Mod: operator.mod,
}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_eval(node.operand))
    raise ValueError("unsupported expression")


def calculate(expr: str) -> float:
    tree = ast.parse(expr, mode="eval")
    return _eval(tree)


def main() -> None:
    expr = " ".join(sys.argv[1:]).strip() or "12*8"
    try:
        result = calculate(expr)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(f"{expr} = {result:g}")


if __name__ == "__main__":
    main()
'''
    readme = "# Python calculator\n\nRun `python3 calculator.py 12*8` in Coding Studio. Expressions stay inside a tiny AST sandbox.\n"
    return {
        "projects/python_calculator/calculator.py": calc.replace("calc.py", "calculator.py"),
        "projects/python_calculator/calc.py": calc,
        "projects/python_calculator/README.md": readme,
    }


def apply_dark_mode(workspace: Any) -> dict[str, Any]:
    snippet = "\n/* krypton-dark-mode */\nhtml,body{background:#070b12;color:#e8f6ff}\nbutton,input,select,textarea{background:#132433;color:#e8f6ff;border-color:#245}\n"
    written: dict[str, str] = {}
    files = []
    try:
        files = workspace.list_tree()
    except Exception:
        files = []
    css_files = [item["path"] for item in files if item.get("kind") == "file" and str(item.get("path") or "").endswith(".css")]
    html_files = [item["path"] for item in files if item.get("kind") == "file" and str(item.get("path") or "").endswith(".html")]
    targets = css_files or []
    if not targets and html_files:
        targets = html_files[:1]
    if not targets:
        path = "projects/webapp/styles.css"
        body = "body{font-family:sans-serif}" + snippet
        written[path] = body
        return {"kind": "dark_mode", "files": written, "entry": path, "preview": "", "backend": ""}
    for path in targets[:6]:
        try:
            current = workspace.read_file(path).get("content") or ""
        except Exception:
            current = ""
        if "krypton-dark-mode" in current:
            written[path] = current
            continue
        if path.endswith(".html") and "</head>" in current:
            body = current.replace("</head>", f"<style>{snippet}</style></head>")
        else:
            body = current + snippet
        written[path] = body
    entry = next(iter(written), "")
    preview = next((path for path in written if path.endswith(".html")), next((item for item in html_files), entry))
    return {"kind": "dark_mode", "files": written, "entry": entry, "preview": preview, "backend": ""}


def calculator_apply(a: float, b: float, kind: str) -> float:
    if kind == "add":
        return a + b
    if kind == "sub":
        return a - b
    if kind == "mul":
        return a * b
    if kind == "div":
        if b == 0:
            raise ZeroDivisionError("Cannot divide by zero")
        return a / b
    if kind == "pow":
        return float(a) ** float(b)
    if kind == "mod":
        return float(a) % float(b)
    return b


def _fmt_calc(value: float | int) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return str(number)


def simulate_calculator_keys(keys: list[str]) -> str:
    current = "0"
    stored: float | None = None
    op: str | None = None
    fresh = False
    for key in keys:
        if key.isdigit():
            current = key if (fresh or current == "0") else current + key
            fresh = False
            continue
        if key == "dot":
            if "." not in current:
                current += "."
            continue
        if key == "clear":
            current, stored, op, fresh = "0", None, None, False
            continue
        if key == "sign":
            current = _fmt_calc(-(float(current) or 0.0))
            continue
        if key == "percent":
            current = _fmt_calc(float(current) / 100.0)
            fresh = True
            continue
        value = float(current)
        try:
            if stored is None:
                stored = value
            elif op:
                stored = calculator_apply(stored, value, op)
            current = _fmt_calc(stored)
            op = None if key == "eq" else key
            fresh = True
        except ZeroDivisionError:
            return "Error"
    return current


def _typescript_app() -> dict[str, str]:
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>KRYPTON TypeScript App</title>
  <link rel="stylesheet" href="styles.css" />
</head>
<body>
  <main>
    <h1>TypeScript workspace</h1>
    <button id="go" type="button">Run</button>
    <p id="out">idle</p>
  </main>
  <script src="app.js"></script>
</body>
</html>
"""
    css = "body{margin:0;font-family:Arial,sans-serif;background:#070b12;color:#e8f6ff;display:grid;place-items:center;min-height:100vh}button{padding:12px 18px;border:0;border-radius:10px;background:#12b6ff;color:#041018;font-weight:700}"
    js = 'document.getElementById("go").onclick=function(){document.getElementById("out").textContent="ready";};'
    ts = """// On-device TypeScript compile is not available. Preview runs app.js.
const out = document.getElementById("out");
document.getElementById("go")?.addEventListener("click", () => {
  if (out) out.textContent = "ready";
});
"""
    return {
        "projects/typescript_app/index.html": html,
        "projects/typescript_app/styles.css": css,
        "projects/typescript_app/app.js": js,
        "projects/typescript_app/app.ts": ts,
        "projects/typescript_app/README.md": "# TypeScript app\n\nLive preview runs `app.js`. TypeScript compile is not bundled in the APK, so `app.ts` is source-only.\n",
    }


def _sql_script() -> dict[str, str]:
    sql = """-- Saved SQL. KRYPTON does not ship a database runtime.
SELECT 1 AS ok;
"""
    return {
        "projects/sql_query/query.sql": sql,
        "projects/sql_query/README.md": "# SQL\n\nThis workspace stores SQL source. No database engine is bundled, so Run shows an unsupported-runtime message instead of fake results.\n",
    }


def _shell_script() -> dict[str, str]:
    script = """#!/usr/bin/env bash
set -euo pipefail
echo "KRYPTON shell workspace"
"""
    return {
        "projects/shell/script.sh": script,
        "projects/shell/README.md": "# Shell\n\nSaved as source. If a local shell exists it can run this file; otherwise Coding Studio reports an unsupported runtime instead of fake success.\n",
    }


def _json_config() -> dict[str, str]:
    return {
        "projects/json_config/config.json": '{\n  "name": "krypton",\n  "ok": true\n}\n',
        "projects/json_config/README.md": "# JSON\n\nConfig is stored in the workspace. JSON is not executed.\n",
    }


TEMPLATES = {
    "python_calculator": _python_calculator,
    "calculator": _calculator,
    "landing": _landing,
    "portfolio": _portfolio,
    "dashboard": _dashboard,
    "webapp": _webapp,
    "typescript": _typescript_app,
    "api": _api,
    "sql": _sql_script,
    "shell": _shell_script,
    "json": _json_config,
}


def scaffold_project(kind: str) -> dict[str, Any]:
    key = (kind or "").strip().lower()
    factory = TEMPLATES.get(key)
    if factory is None:
        factory = TEMPLATES["webapp"]
        key = "webapp"
    files = factory()
    return {
        "kind": key,
        "files": files,
        "entry": next((path for path in files if path.endswith("index.html")), next(iter(files))),
        "preview": next((path for path in files if path.endswith("index.html")), ""),
        "backend": next((path for path in files if path.endswith(".py")), ""),
    }
