import { defineConfig } from "@playwright/test";
import { tmpdir } from "node:os";
import { join } from "node:path";
const port = Number(process.env.SR_TEST_PORT || 8251);
const site = "http://127.0.0.1:" + (port + 1);
const api = "http://127.0.0.1:" + port;
export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 90000,
  expect: { timeout: 15000 },
  use: {
    baseURL: site,
    viewport: { width: 1440, height: 980 },
    channel: process.env.CI ? undefined : "chrome",
    launchOptions: { args: ["--enable-unsafe-swiftshader"] },
    screenshot: "only-on-failure",
  },
  webServer: process.env.SR_EXISTING
    ? []
    : [
        {
          command:
            (process.env.SAFEREV_PYTHON || "python") +
            " -m uvicorn backend.app.main:app --port " +
            port,
          cwd: "..",
          url: api + "/health",
          env: {
            FIREPLAN_DB_PATH: join(
              tmpdir(),
              "review-" + Date.now() + ".sqlite3",
            ),
            AGNES_API_KEY: "",
          },
        },
        {
          command: "npm run dev -- --port " + (port + 1),
          url: site,
          env: { SAFEREV_API_PROXY_TARGET: api },
        },
      ],
});
