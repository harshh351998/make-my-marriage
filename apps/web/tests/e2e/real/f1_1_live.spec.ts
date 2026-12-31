import { randomBytes } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

const WEB_BASE_URL = (process.env.MMM_E2E_WEB_BASE_URL?.trim() || "http://localhost:3000").replace(
  /\/+$/,
  "",
);
const API_HEALTH_READY =
  process.env.MMM_E2E_API_HEALTH_URL?.trim() || "http://127.0.0.1:8000/health/ready";

function escapeRegex(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function findVerificationUrlInConsoleLog(logPath: string, targetEmail: string): string | null {
  if (!existsSync(logPath)) {
    return null;
  }
  const content = readFileSync(logPath, "utf8");
  const blocks = content.split("[DEV EMAIL SINK");
  const regex = new RegExp(
    `Action URL:\\s*(${escapeRegex(WEB_BASE_URL)}\\/auth\\/verify-email#token=[A-Za-z0-9_-]{43})`,
  );
  for (let i = blocks.length - 1; i >= 0; i -= 1) {
    const block = blocks[i];
    if (!block.includes("Type: email_verification")) continue;
    if (!block.includes(`To: ${targetEmail}`)) continue;
    const match = block.match(regex);
    if (match?.[1]) {
      return match[1];
    }
  }
  return null;
}

test.describe("F1.1 real browser integration (FastAPI + PostgreSQL 18.7)", () => {
  test("registers unique synthetic user, verifies via console sink URL, and rejects replay", async ({
    page,
  }) => {
    const logPath = process.env.MMM_E2E_CONSOLE_LOG_PATH?.trim();
    test.skip(
      !logPath,
      "Set MMM_E2E_CONSOLE_LOG_PATH to the local FastAPI stdout log capturing the dev console sink.",
    );

    const ready = await fetch(API_HEALTH_READY).catch(() => null);
    test.skip(
      !ready || !ready.ok,
      `FastAPI backend is not ready at ${API_HEALTH_READY} (HTTP ${ready?.status ?? "unreachable"}).`,
    );

    const suffix = randomBytes(5).toString("hex");
    const email = `e2e-live-${suffix}@example.test`;
    const password = `SyntheticE2E-${randomBytes(8).toString("hex")}!`;

    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // 1. Register unique synthetic account (never touches existing accounts).
    await page.goto("/auth/register");
    await page.getByLabel("Full name").fill(`E2E Live ${suffix}`);
    await page.getByLabel("Email address").fill(email);
    await page.getByLabel("Passphrase", { exact: true }).fill(password);
    await page.getByLabel("Confirm passphrase", { exact: true }).fill(password);
    const [regRes] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/register")),
      page.getByRole("button", { name: "Create Account" }).click(),
    ]);
    expect(regRes.status()).toBe(202);
    await expect(page.getByText("Check your inbox.")).toBeVisible();

    // 2. Read verification link safely in memory (never log/print token).
    let actionUrl: string | null = null;
    for (let attempt = 0; attempt < 20; attempt += 1) {
      actionUrl = findVerificationUrlInConsoleLog(logPath as string, email);
      if (actionUrl) break;
      await page.waitForTimeout(250);
    }
    expect(actionUrl, "Verification link was not found in MMM_E2E_CONSOLE_LOG_PATH.").toBeTruthy();

    // 3. Verify token -> URL fragment stripped + Email verified (strictly zero console errors).
    const [verifyRes] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/email/verify")),
      page.goto(actionUrl as string),
    ]);
    expect(verifyRes.status()).toBe(200);
    await expect(page.getByText("Email verified — your account is now active.")).toBeVisible();
    expect(page.url()).not.toContain("token=");
    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);

    // 4. Replay same token on fresh document load -> rejected safely with HTTP 400.
    // Chromium emits a standard "Failed to load resource: ... 400" console message
    // for the intentionally triggered 400 response.
    await page.goto("about:blank");
    const [replayRes] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/email/verify")),
      page.goto(actionUrl as string),
    ]);
    expect(replayRes.status()).toBe(400);
    await expect(page.getByText("Verification unavailable")).toBeVisible();
    expect(page.url()).not.toContain("token=");

    expect(pageErrors).toEqual([]);
    const unexpectedConsoleErrors = consoleErrors.filter(
      (msg) => !msg.includes("status of 400"),
    );
    expect(unexpectedConsoleErrors).toEqual([]);
  });
});
