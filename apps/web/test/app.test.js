import { test, after } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { createApp } from "../src/app.js";

function listen(server) {
  return new Promise((resolve) => server.listen(0, () => resolve(`http://localhost:${server.address().port}`)));
}

// Dịch vụ AI giả, trả đúng định dạng trong contracts/ai-api.yaml.
const fakeAi = http.createServer((req, res) => {
  res.writeHead(200, { "content-type": "application/json" });
  res.end(JSON.stringify({ comments: [{ severity: "info", message: "ok" }], model_version: "fake" }));
});
const aiUrl = await listen(fakeAi);
const web = createApp({ aiUrl });
const webUrl = await listen(web);
after(() => { fakeAi.close(); web.close(); });

test("GET /health", async () => {
  const res = await fetch(`${webUrl}/health`);
  assert.equal(res.status, 200);
  assert.equal((await res.json()).status, "ok");
});

test("POST /api/plan/review chuyển tiếp sang AI", async () => {
  const res = await fetch(`${webUrl}/api/plan/review`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ program: "CS", plan: [] }),
  });
  assert.equal(res.status, 200);
  assert.equal((await res.json()).model_version, "fake");
});

test("trả 502 khi AI không chạy", async () => {
  const broken = createApp({ aiUrl: "http://127.0.0.1:1" });
  const url = await listen(broken);
  const res = await fetch(`${url}/api/plan/review`, { method: "POST", body: "{}" });
  assert.equal(res.status, 502);
  broken.close();
});
