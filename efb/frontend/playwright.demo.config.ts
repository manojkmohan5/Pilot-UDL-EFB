import { defineConfig } from "@playwright/test";

// The full walkthrough (e2e-demo/), run in a visible Chrome window, slowed
// down so people can follow it. It uses servers that are already running:
//
//   backend:  EFB_ANNOTATION_SYNC_ENABLED=1 EFB_DEVICE_AUDIT_ENABLED=1 \
//             python manage.py runserver 127.0.0.1:8001
//   frontend: VITE_DATA_SOURCE=api VITE_AUTH_MODE=api API_PROXY_TARGET=http://127.0.0.1:8001 \
//             npx vite build && npx vite preview --port 5175
//
// and the demo accounts from backend/generate_demo_accounts.py. The password
// is read from EFB_DEMO_PASSWORD or backend/auth_data/demo_password.txt.
export default defineConfig({
  testDir: "e2e-demo",
  testMatch: "*.demo.ts",
  workers: 1,
  retries: 0,
  timeout: 15 * 60_000,
  expect: { timeout: 30_000 },
  reporter: [["list"]],
  use: {
    baseURL: process.env.DEMO_URL ?? "http://127.0.0.1:5175",
    channel: process.env.E2E_CHANNEL ?? "chrome",
    headless: false,
    viewport: { width: 1180, height: 820 },
    hasTouch: true,
    // Set DEMO_VIDEO=1 to record (needs `npx playwright install ffmpeg` once).
    video: process.env.DEMO_VIDEO ? "on" : "off",
    launchOptions: { slowMo: Number(process.env.DEMO_SLOWMO ?? 250) },
  },
});
