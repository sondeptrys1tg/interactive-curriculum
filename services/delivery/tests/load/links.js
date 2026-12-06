// Thử tải các link trong tin nhắn: người nhận mở trang tự quản lý (/preferences) và trang xác nhận (/confirm).
// Sau một lần phát hành lớn, hàng nghìn người bấm link trong vài phút đầu: trang phải vẫn nhanh.
//   python tests/load/fanout.py ...      (ghi tests/load/out/tokens.json)
//   docker compose -f compose.yaml -f compose.test.yaml -f compose.load.yaml --profile k6 run --rm k6
// Ngưỡng (đạt thì k6 thoát 0): lỗi < 1%, p95 < 500 ms.
import http from "k6/http";
import { check } from "k6";

const tokens = JSON.parse(open("/scripts/out/tokens.json"));
const BASE = __ENV.BASE_URL || "http://localhost:8080";

export const options = {
  scenarios: {
    links: {
      executor: "ramping-arrival-rate",
      startRate: 10,
      timeUnit: "1s",
      preAllocatedVUs: 50,
      maxVUs: 200,
      stages: [
        { target: 100, duration: "20s" },   // tăng dần tới 100 yêu cầu/giây
        { target: 100, duration: "60s" },   // giữ 1 phút
        { target: 0, duration: "10s" },
      ],
    },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<500"],
  },
};

export default function () {
  const token = tokens[Math.floor(Math.random() * tokens.length)];
  const page = Math.random() < 0.8 ? "preferences" : "confirm";
  const res = http.get(`${BASE}/${page}?token=${token}`, { tags: { page } });
  check(res, { "200": (r) => r.status === 200 });
}
