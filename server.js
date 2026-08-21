const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");

const PORT = Number(process.env.PORT || 3000);
const HOST = process.env.HOST || "0.0.0.0";
const messages = [];

function sendJson(res, statusCode, payload) {
  res.writeHead(statusCode, { "Content-Type": "application/json" });
  res.end(JSON.stringify(payload));
}

function serveStatic(req, res) {
  const filePath =
    req.url === "/"
      ? path.join(__dirname, "public", "index.html")
      : path.join(__dirname, "public", req.url.slice(1));

  if (!filePath.startsWith(path.join(__dirname, "public"))) {
    sendJson(res, 403, { error: "Forbidden" });
    return;
  }

  fs.readFile(filePath, (error, content) => {
    if (error) {
      sendJson(res, 404, { error: "Not found" });
      return;
    }

    const ext = path.extname(filePath);
    const contentType =
      ext === ".html"
        ? "text/html; charset=utf-8"
        : ext === ".js"
          ? "text/javascript; charset=utf-8"
          : ext === ".css"
            ? "text/css; charset=utf-8"
            : "application/octet-stream";

    res.writeHead(200, { "Content-Type": contentType });
    res.end(content);
  });
}

const server = http.createServer((req, res) => {
  if (req.method === "GET" && req.url === "/api/health") {
    sendJson(res, 200, { status: "ok", service: "krypton" });
    return;
  }

  if (req.method === "GET" && req.url === "/api/messages") {
    sendJson(res, 200, { messages });
    return;
  }

  if (req.method === "POST" && req.url === "/api/messages") {
    let body = "";

    req.on("data", (chunk) => {
      body += chunk;
    });

    req.on("end", () => {
      try {
        const parsed = JSON.parse(body || "{}");
        const text = String(parsed.text || "").trim();

        if (!text) {
          sendJson(res, 400, { error: "Message text is required" });
          return;
        }

        const message = {
          id: messages.length + 1,
          text,
          createdAt: new Date().toISOString(),
        };

        messages.push(message);
        sendJson(res, 201, { message });
      } catch {
        sendJson(res, 400, { error: "Invalid JSON body" });
      }
    });

    return;
  }

  if (req.method === "GET") {
    serveStatic(req, res);
    return;
  }

  sendJson(res, 405, { error: "Method not allowed" });
});

server.listen(PORT, HOST, () => {
  const address = server.address();
  const boundPort = typeof address === "object" && address ? address.port : PORT;
  console.log(`KRYPTON dev server listening on http://${HOST}:${boundPort}`);
});
