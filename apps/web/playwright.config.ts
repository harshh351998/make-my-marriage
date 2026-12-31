import { defineConfig } from "@playwright/test";

const BASE_URL = process.env.MMM_E2E_WEB_BASE_URL?.trim() || "http://localhost:3000";

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 30_000,
  expect: {
    timeout: 8_000,
  },
  globalSetup: "./tests/e2e/global-setup.ts",
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: BASE_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "mocked-desktop-1280",
      testMatch: /mocked\/.*\.spec\.ts/,
      use: {
        browserName: "chromium",
        viewport: { width: 1280, height: 800 },
      },
    },
    {
      name: "mocked-tablet-768",
      testMatch: /mocked\/.*\.spec\.ts/,
      use: {
        browserName: "chromium",
        viewport: { width: 768, height: 1024 },
      },
    },
    {
      name: "mocked-mobile-375",
      testMatch: /mocked\/.*\.spec\.ts/,
      use: {
        browserName: "chromium",
        viewport: { width: 375, height: 812 },
      },
    },
    {
      name: "real-integration",
      testMatch: /real\/.*\.spec\.ts/,
      use: {
        browserName: "chromium",
        viewport: { width: 1280, height: 800 },
        // Never persist raw verification URLs or tokens into Playwright traces/screenshots.
        trace: "off",
        screenshot: "off",
      },
    },
  ],
});
