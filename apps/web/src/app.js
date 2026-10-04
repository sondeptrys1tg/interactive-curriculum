// Web: bản giữ chỗ. Người làm Dev thay bằng app thật (Next.js, Express, ...),
// miễn là giữ các lệnh npm run lint/test/build và endpoint /health.
import http from "node:http";

function sendJson(res, status, body) {
  res.writeHead(status, { "content-type": "application/json; charset=utf-8" });
  res.end(JSON.stringify(body));
}

async function readBody(req) {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  return Buffer.concat(chunks).toString("utf8");
}

export function createApp({ aiUrl, version = "dev" }) {
  return http.createServer(async (req, res) => {
    if (req.method === "GET" && req.url === "/health") {
      return sendJson(res, 200, { status: "ok", service: "web", version });
    }

    // Chuyển kế hoạch của sinh viên sang dịch vụ AI để lấy nhận xét.
    if (req.method === "POST" && req.url === "/api/plan/review") {
      try {
        const upstream = await fetch(`${aiUrl}/v1/plan/review`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: await readBody(req),
          signal: AbortSignal.timeout(5000),
        });
        return sendJson(res, upstream.status, await upstream.json());
      } catch (err) {
        return sendJson(res, 502, { error: "Không gọi được dịch vụ AI", detail: err.message });
      }
    }

    sendJson(res, 404, { error: "Not found" });
  });
}
