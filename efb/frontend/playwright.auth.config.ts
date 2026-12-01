import { defineConfig } from "@playwright/test";

// Signed-in browser tests: the built app (with its service worker) in API
// sign-in mode, against an API that requires sign-in, as a normal install
// does. Separate ports (8102, 5203, and 8199 for the fake portal) from the regression suite, so the two
// suites never fight over a server. See scripts/e2e-auth-backend.sh.
const channel = process.env.E2E_CHANNEL ?? "chrome";

export default defineConfig({
  testDir: "e2e-auth",
  testMatch: "*.e2e.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 20_000 },
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:5203",
    channel: channel || undefined,
    viewport: { width: 1366, height: 1024 },
    trace: "retain-on-failure",
  },
  webServer: [
    {
      // Stand-in for Team A's admin portal: synthetic forms only.
      command: "python3 e2e-auth/fake_portal.py",
      url: "http://127.0.0.1:8199/_health",
      timeout: 30_000,
      reuseExistingServer: false,
      stdout: "ignore",
    },
    {
      command: "../scripts/e2e-auth-backend.sh",
      url: "http://127.0.0.1:8102/api/health/",
      timeout: 240_000,
      reuseExistingServer: false,
      stdout: "ignore",
    },
    {
      command:
        "npx vite build --outDir dist-e2e-auth --emptyOutDir && npx vite preview --outDir dist-e2e-auth --host 127.0.0.1 --port 5203 --strictPort",
      url: "http://127.0.0.1:5203/",
      timeout: 180_000,
      reuseExistingServer: false,
      stdout: "ignore",
      env: {
        VITE_AUTH_MODE: "api",
        VITE_DATA_SOURCE: "api",
        API_PROXY_TARGET: "http://127.0.0.1:8102",
      },
    },
  ],
});
