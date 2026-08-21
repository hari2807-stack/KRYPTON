const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

const { spawn } = require("node:child_process");

function request(port, method, urlPath, body) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        hostname: "127.0.0.1",
        port,
        path: urlPath,
        method,
        headers: body ? { "Content-Type": "application/json" } : undefined,
      },
      (res) => {
        let data = "";
        res.on("data", (chunk) => {
          data += chunk;
        });
        res.on("end", () => {
          resolve({
            statusCode: res.statusCode,
            body: data ? JSON.parse(data) : null,
          });
        });
      },
    );

    req.on("error", reject);

    if (body) {
      req.write(JSON.stringify(body));
    }

    req.end();
  });
}

test("health and message API", async () => {
  const child = spawn(process.execPath, ["server.js"], {
    cwd: `${__dirname}/..`,
    env: { ...process.env, PORT: "3456", HOST: "127.0.0.1" },
    stdio: ["ignore", "pipe", "pipe"],
  });

  let port = 3456;
  await new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error("Server did not start")), 5000);

    child.stdout.on("data", () => {
      clearTimeout(timeout);
      resolve();
    });

    child.on("error", reject);
  });

  try {
    const health = await request(port, "GET", "/api/health");
    assert.equal(health.statusCode, 200);
    assert.equal(health.body.status, "ok");

    const created = await request(port, "POST", "/api/messages", {
      text: "hello krypton",
    });
    assert.equal(created.statusCode, 201);
    assert.equal(created.body.message.text, "hello krypton");

    const listed = await request(port, "GET", "/api/messages");
    assert.equal(listed.statusCode, 200);
    assert.equal(listed.body.messages.length, 1);
  } finally {
    child.kill();
  }
});
