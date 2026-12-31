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

function findSinkUrl(
  logPath: string,
  targetEmail: string,
  kind: "email_verification" | "password_reset",
  pathPrefix: string,
  separator: "?" | "#",
): string | null {
  if (!existsSync(logPath)) {
    return null;
  }
  const content = readFileSync(logPath, "utf8");
  const blocks = content.split("[DEV EMAIL SINK");
  const escapedSep = separator === "?" ? "\\?" : "#";
  const regex = new RegExp(
    `Action URL:\\s*(${escapeRegex(WEB_BASE_URL)}${pathPrefix}${escapedSep}token=[A-Za-z0-9_-]{43})`,
  );
  for (let i = blocks.length - 1; i >= 0; i -= 1) {
    const block = blocks[i];
    if (!block.includes(`Type: ${kind}`)) continue;
    if (!block.includes(`To: ${targetEmail}`)) continue;
    const match = block.match(regex);
    if (match?.[1]) {
      return match[1];
    }
  }
  return null;
}

test.describe("F1.2 real browser integration (FastAPI + PostgreSQL 18.7)", () => {
  test("register -> verify -> login -> reload -> single revoke -> CSRF logout-all -> #token reset -> replay denied", async ({
    browser,
    page,
    context,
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
    const email = `e2e-f12-${suffix}@example.test`;
    const oldPassword = `OldLiveE2E-${randomBytes(6).toString("hex")}!`;
    const newPassword = `NewLiveE2E-${randomBytes(6).toString("hex")}!`;

    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // 1. Register unique synthetic account.
    await page.goto("/auth/register");
    await page.getByLabel("Full name").fill(`E2E F1.2 ${suffix}`);
    await page.getByLabel("Email address").fill(email);
    await page.getByLabel("Passphrase", { exact: true }).fill(oldPassword);
    await page.getByLabel("Confirm passphrase", { exact: true }).fill(oldPassword);
    const [regRes] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/register")),
      page.getByRole("button", { name: "Create Account" }).click(),
    ]);
    expect(regRes.status()).toBe(202);

    // 2. Verify via console sink URL (#token=).
    let verifyUrl: string | null = null;
    for (let i = 0; i < 20; i += 1) {
      verifyUrl = findSinkUrl(logPath as string, email, "email_verification", "/auth/verify-email", "#");
      if (verifyUrl) break;
      await page.waitForTimeout(250);
    }
    expect(verifyUrl).toBeTruthy();
    await page.goto(verifyUrl as string);
    await expect(page.getByText("Email verified — your account is now active.")).toBeVisible();

    // 3. Login -> HttpOnly session cookie + redirect to /settings/sessions.
    await page.goto("/auth/login");
    await page.getByLabel("Email address").fill(email);
    await page.getByLabel("Passphrase").fill(oldPassword);
    const [loginRes] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/login")),
      page.getByRole("button", { name: "Sign In" }).click(),
    ]);
    expect(loginRes.status()).toBe(200);
    await expect(page).toHaveURL(`${WEB_BASE_URL}/settings/sessions`);
    await expect(page.getByText("Current browser session")).toBeVisible();

    const cookies = await context.cookies(WEB_BASE_URL);
    const sessCookie = cookies.find((c) => c.name === "mmm_session" || c.name === "__Host-mmm_session");
    expect(sessCookie?.httpOnly).toBe(true);

    // 4. Persist across reload.
    await page.reload();
    await expect(page.getByText("Current browser session")).toBeVisible();

    // 5. Missing CSRF header must be rejected by live backend behind Next.js proxy.
    const noCsrfRes = await page.evaluate(async () => {
      const res = await fetch("/api/v1/auth/logout-all", {
        method: "POST",
        credentials: "same-origin",
      });
      return res.status;
    });
    expect(noCsrfRes).toBe(403);

    // 5b. Open second independent browser context, verify single-session revocation from Context A.
    const ctxB = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const pageB = await ctxB.newPage();
    try {
      await pageB.goto(`${WEB_BASE_URL}/auth/login`);
      await pageB.getByLabel("Email address").fill(email);
      await pageB.getByLabel("Passphrase").fill(oldPassword);
      const [loginBRes] = await Promise.all([
        pageB.waitForResponse((r) => r.url().includes("/api/v1/auth/login")),
        pageB.getByRole("button", { name: "Sign In" }).click(),
      ]);
      expect(loginBRes.status()).toBe(200);
      await expect(pageB).toHaveURL(`${WEB_BASE_URL}/settings/sessions`);

      await page.reload();
      await expect(page.getByRole("button", { name: "Revoke" })).toBeVisible();
      await page.getByRole("button", { name: "Revoke" }).click();
      const [revokeRes] = await Promise.all([
        page.waitForResponse(
          (r) => r.request().method() === "DELETE" && r.url().includes("/api/v1/auth/sessions/"),
        ),
        page.getByRole("button", { name: "Confirm" }).click(),
      ]);
      expect(revokeRes.status()).toBe(200);
      await expect(page.getByText("Session revoked.").first()).toBeVisible();

      // Context B must now be invalidated on reload; Context A remains valid.
      await pageB.reload();
      await expect(pageB).toHaveURL(/\/auth\/login\?next=\/settings\/sessions&reason=expired/);
    } finally {
      await ctxB.close();
    }

    // 6. Logout-all via UI (sends X-CSRF-Token) invalidates current session.
    await page.getByRole("button", { name: "Sign out of all devices" }).click();
    await page.getByRole("button", { name: "Confirm sign out all" }).click();
    await expect(page).toHaveURL(/\/auth\/login\?reason=signed_out/);

    // 7. Request password reset -> extract #token= fragment from console sink.
    await page.goto("/auth/forgot-password");
    await page.getByLabel("Email address").fill(email);
    const [forgotRes] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/password/forgot")),
      page.getByRole("button", { name: "Send Reset Link" }).click(),
    ]);
    expect(forgotRes.status()).toBe(202);

    let resetUrl: string | null = null;
    for (let i = 0; i < 20; i += 1) {
      resetUrl = findSinkUrl(logPath as string, email, "password_reset", "/auth/reset-password", "#");
      if (resetUrl) break;
      await page.waitForTimeout(250);
    }
    expect(resetUrl).toBeTruthy();

    // 8. Visit #token= reset URL -> Referrer-Policy header + fragment immediately stripped -> update password.
    const resetDocResp = await page.goto(resetUrl as string);
    expect(resetDocResp?.headers()["referrer-policy"]).toBe("no-referrer");
    await expect(page.getByLabel("New passphrase", { exact: true })).toBeVisible();
    expect(page.url()).not.toContain("#token=");
    await page.getByLabel("New passphrase", { exact: true }).fill(newPassword);
    await page.getByLabel("Confirm new passphrase").fill(newPassword);
    const [rstRes] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/password/reset")),
      page.getByRole("button", { name: "Update Passphrase" }).click(),
    ]);
    expect(rstRes.status()).toBe(200);
    await expect(page.getByText("Passphrase updated").first()).toBeVisible();

    // 9. Replay reset link via a fresh document load -> rejected safely with 400.
    await page.goto("about:blank");
    await page.goto(resetUrl as string);
    await page.getByLabel("New passphrase", { exact: true }).fill(newPassword);
    await page.getByLabel("Confirm new passphrase").fill(newPassword);
    const [repRes] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/password/reset")),
      page.getByRole("button", { name: "Update Passphrase" }).click(),
    ]);
    expect(repRes.status()).toBe(400);
    await expect(page.getByText("Reset link unavailable")).toBeVisible();

    // 10. Old password rejected (401); new password logs in (200).
    await page.goto("/auth/login");
    await page.getByLabel("Email address").fill(email);
    await page.getByLabel("Passphrase").fill(oldPassword);
    const [badLogin] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/login")),
      page.getByRole("button", { name: "Sign In" }).click(),
    ]);
    expect(badLogin.status()).toBe(401);

    await page.getByLabel("Passphrase").fill(newPassword);
    const [goodLogin] = await Promise.all([
      page.waitForResponse((r) => r.url().includes("/api/v1/auth/login")),
      page.getByRole("button", { name: "Sign In" }).click(),
    ]);
    expect(goodLogin.status()).toBe(200);
    await expect(page).toHaveURL(`${WEB_BASE_URL}/settings/sessions`);

    expect(pageErrors).toEqual([]);
  });
});
