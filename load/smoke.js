// k6 smoke test — run after every staging deploy and in `make e2e`; thresholds = the product's SLOs.
//   BASE_URL=https://staging.fori.resana.ai APPLY_URL=https://staging.kar.resana.ai SLUG=<an open ad> \
//     TOKEN=$(make -s token) k6 run load/smoke.js
import http from "k6/http";
import { check, sleep } from "k6";

const BASE = __ENV.BASE_URL || "http://localhost:3000";
const APPLY = __ENV.APPLY_URL || "http://localhost:3002";
const API = __ENV.API_URL || `${BASE}/api`;
const AUTH = { headers: { Authorization: `Bearer ${__ENV.TOKEN}`, "X-Resana-Org": __ENV.ORG || "org_demo" } };

export const options = {
  scenarios: {
    smoke: { executor: "constant-vus", vus: 5, duration: "1m" },
    // the 21:00 ad peak: people opening one ad from a channel post at once
    peak: {
      executor: "ramping-arrival-rate",
      exec: "peak",
      startRate: 5,
      timeUnit: "1s",
      preAllocatedVUs: 50,
      stages: [
        { target: 50, duration: "30s" },
        { target: 50, duration: "30s" },
      ],
      startTime: "1m",
    },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"], // availability SLO 99.9% with headroom for a 1-minute sample
    "http_req_duration{kind:api}": ["p(99)<500"], // API latency SLO: 99% under 500 ms
    "http_req_duration{kind:public}": ["p(99)<250"], // the public ad read sits on the booking path
    "http_req_duration{kind:page}": ["p(95)<1500"],
  },
};

export default function () {
  const landing = http.get(`${BASE}/`, { tags: { kind: "page" } });
  check(landing, { "console landing 200": (r) => r.status === 200 });

  const home = http.get(`${APPLY}/`, { tags: { kind: "page" } });
  check(home, { "apply home 200": (r) => r.status === 200 });

  const ready = http.get(`${API}/readyz`, { tags: { kind: "api" } });
  check(ready, { "api ready": (r) => r.status === 200 });

  if (__ENV.SLUG) {
    const ad = http.get(`${API}/v1/public/openings/${__ENV.SLUG}`, { tags: { kind: "public" } });
    check(ad, { "ad 200": (r) => r.status === 200 });
    const page = http.get(`${APPLY}/j/${__ENV.SLUG}`, { tags: { kind: "page" } });
    check(page, { "ad page 200": (r) => r.status === 200 });
  }

  if (__ENV.TOKEN) {
    const me = http.get(`${API}/v1/me`, { ...AUTH, tags: { kind: "api" } });
    check(me, { "me 200": (r) => r.status === 200 });
  }
  sleep(1);
}

export function peak() {
  if (!__ENV.SLUG) return;
  const ad = http.get(`${API}/v1/public/openings/${__ENV.SLUG}`, { tags: { kind: "public" } });
  check(ad, { "ad 200": (r) => r.status === 200 });
}
