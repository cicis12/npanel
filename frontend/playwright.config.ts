import { defineConfig } from "@playwright/test";

const apiPort = process.env.E2E_API_PORT || "8000";
const webPort = process.env.E2E_WEB_PORT || "3000";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 45_000,
  use: {
    baseURL: `http://localhost:${webPort}`,
    browserName: "chromium",
    trace: "off",
  },
  webServer: [
    {
      command: "cd ../backend && ../.venv/bin/python -m tests.browser_server",
      url: `http://127.0.0.1:${apiPort}/api/health`,
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command: `yarn start --port ${webPort}`,
      url: `http://localhost:${webPort}`,
      reuseExistingServer: false,
      timeout: 30_000,
    },
  ],
});
