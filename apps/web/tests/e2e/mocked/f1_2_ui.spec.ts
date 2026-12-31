import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

const VISUAL_DIR = path.resolve(process.cwd(), "visual-review");
const SYNTHETIC_TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde";
const SESSION_CUR_ID = "11111111-1111-4111-8111-111111111111";
const SESSION_OTHER_ID = "22222222-2222-4222-8222-222222222222";

function watchPageErrors(page: Page): string[] {
  const pageErrors: string[] = [];
  page.on("pageerror", (err) => pageErrors.push(err.message));
  return pageErrors;
}

async function expectNoHorizontalOverflow(page: Page): Promise<void> {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
  expect(metrics.scrollWidth).toBeLessThanOrEqual(metrics.clientWidth);
}

test.describe("F1.2 mocked UI, auth flows, sessions & responsive checks", () => {
  test("login validation, generic failure, rate limit, safe next redirect & screenshot", async ({
    page,
  }, testInfo) => {
    const pageErrors = watchPageErrors(page);
    let loggedIn = false;
    let loginAttempts = 0;

    await page.route("**/api/v1/auth/me", async (route) => {
      if (!loggedIn) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({
            success: false,
            error: { code: "AUTH_SESSION_EXPIRED", message: "Expired.", details: [] },
            meta: { request_id: "mock-me-401" },
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: "00000000-0000-4000-8000-000000000001",
            account_status: "ACTIVE",
            email_verified: true,
            session_id: SESSION_CUR_ID,
            idle_expires_at: "2026-12-30T20:00:00Z",
            absolute_expires_at: "2027-01-06T08:00:00Z",
          },
          meta: { request_id: "mock-me-200" },
        }),
      });
    });

    await page.route("**/api/v1/auth/sessions", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: [
            {
              id: SESSION_CUR_ID,
              created_at: "2026-12-30T08:00:00Z",
              last_seen_at: "2026-12-30T08:15:00Z",
              idle_expires_at: "2026-12-30T20:15:00Z",
              absolute_expires_at: "2027-01-06T08:00:00Z",
              is_current: true,
            },
          ],
          meta: { request_id: "mock-sess-1" },
        }),
      });
    });

    await page.route("**/api/v1/auth/login", async (route) => {
      loginAttempts += 1;
      if (loginAttempts === 1) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({
            success: false,
            error: {
              code: "AUTH_INVALID_CREDENTIALS",
              message: "Invalid email or password.",
              details: [],
            },
            meta: { request_id: "mock-login-401" },
          }),
        });
        return;
      }
      if (loginAttempts === 2) {
        await route.fulfill({
          status: 429,
          contentType: "application/json",
          body: JSON.stringify({
            success: false,
            error: {
              code: "RATE_LIMITED",
              message: "Too many requests.",
              details: [],
            },
            meta: { request_id: "mock-login-429" },
          }),
        });
        return;
      }
      loggedIn = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            user: {
              id: "00000000-0000-4000-8000-000000000001",
              account_status: "ACTIVE",
              email_verified: true,
            },
          },
          meta: { request_id: "mock-login-200" },
        }),
      });
    });

    // External open-redirect ?next= must fall back safely to /settings/sessions.
    await page.goto("/auth/login?next=https://evil.example/phish");
    await expectNoHorizontalOverflow(page);

    mkdirSync(VISUAL_DIR, { recursive: true });
    await page.screenshot({
      path: path.join(VISUAL_DIR, `login-${testInfo.project.name}.png`),
      fullPage: true,
    });

    // Empty validation.
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page.getByText("Enter your email address.")).toBeVisible();
    await expect(page.getByText("Enter your passphrase.")).toBeVisible();
    expect(loginAttempts).toBe(0);

    // 401 failure, then 429 rate limit, then 200 safe redirect.
    await page.getByLabel("Email address").fill("couple@example.test");
    await page.getByLabel("Passphrase").fill("WrongPassphrase!2026");
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page.getByText("Invalid email or password.")).toBeVisible();

    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page.getByText("Too many sign-in attempts. Please wait and try again.")).toBeVisible();

    await page.getByLabel("Passphrase").fill("CorrectPassphrase!2026");
    await page.getByRole("button", { name: "Sign In" }).click();
    await expect(page).toHaveURL("http://localhost:3000/settings/sessions");
    await expect(page.getByText("Current browser session")).toBeVisible();

    expect(pageErrors).toEqual([]);
  });

  test("forgot password and #token fragment reset strip, Referrer-Policy & error state", async ({
    page,
  }, testInfo) => {
    const pageErrors = watchPageErrors(page);
    await page.route("**/api/v1/auth/me", async (route) => {
      await route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify({
          success: false,
          error: { code: "AUTH_SESSION_EXPIRED", message: "Expired.", details: [] },
          meta: { request_id: "mock-me" },
        }),
      });
    });

    await page.route("**/api/v1/auth/password/forgot", async (route) => {
      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { message: "If the account is eligible, a password reset link has been sent." },
          meta: { request_id: "mock-forgot" },
        }),
      });
    });

    await page.goto("/auth/forgot-password");
    await expectNoHorizontalOverflow(page);
    mkdirSync(VISUAL_DIR, { recursive: true });
    await page.screenshot({
      path: path.join(VISUAL_DIR, `forgot-password-${testInfo.project.name}.png`),
      fullPage: true,
    });

    await page.getByLabel("Email address").fill("couple@example.test");
    await page.getByRole("button", { name: "Send Reset Link" }).click();
    await expect(page.getByText("Check your email")).toBeVisible();

    // Reset page with #token= fragment: Referrer-Policy header + immediate hash removal.
    await page.route("**/api/v1/auth/password/reset", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { message: "Password updated." },
          meta: { request_id: "mock-reset-ok" },
        }),
      });
    });

    const resetResp = await page.goto(`/auth/reset-password#token=${SYNTHETIC_TOKEN}`);
    expect(resetResp?.headers()["referrer-policy"]).toBe("no-referrer");
    await expect(page.getByLabel("New passphrase", { exact: true })).toBeVisible();
    expect(page.url()).not.toContain("#token=");
    expect(page.url()).not.toContain(SYNTHETIC_TOKEN);
    await expectNoHorizontalOverflow(page);

    mkdirSync(VISUAL_DIR, { recursive: true });
    await page.screenshot({
      path: path.join(VISUAL_DIR, `reset-password-${testInfo.project.name}.png`),
      fullPage: true,
    });

    // D-01: changing New passphrase with empty confirm does not warn prematurely,
    // and changing New passphrase AFTER confirm is filled flags mismatch on blur.
    await page.getByLabel("New passphrase", { exact: true }).fill("NewStrongPassphrase!2026");
    await page.getByLabel("New passphrase", { exact: true }).blur();
    await expect(page.getByText("Passphrases do not match.")).toBeHidden();

    await page.getByLabel("Confirm new passphrase").fill("NewStrongPassphrase!2026");
    await page.getByLabel("New passphrase", { exact: true }).fill("OtherStrongPassphrase!2026");
    await page.getByLabel("New passphrase", { exact: true }).blur();
    await expect(page.getByText("Passphrases do not match.")).toBeVisible();

    await page.getByLabel("New passphrase", { exact: true }).fill("NewStrongPassphrase!2026");
    await expect(page.getByText("Passphrases do not match.")).toBeHidden();
    await page.getByRole("button", { name: "Update Passphrase" }).click();
    await expect(page.getByText("Passphrase updated").first()).toBeVisible();

    // Missing token -> safe unavailable state.
    await page.goto("/auth/reset-password");
    await expect(page.getByText("Reset link unavailable")).toBeVisible();
    expect(pageErrors).toEqual([]);
  });

  test("sessions page redirects when unauthenticated, lists sessions, revokes one & logs out all", async ({
    page,
  }, testInfo) => {
    const pageErrors = watchPageErrors(page);
    let authed = false;

    await page.route("**/api/v1/auth/me", async (route) => {
      if (!authed) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({
            success: false,
            error: { code: "AUTH_SESSION_EXPIRED", message: "Expired.", details: [] },
            meta: { request_id: "mock-me-401" },
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: "00000000-0000-4000-8000-000000000001",
            account_status: "ACTIVE",
            email_verified: true,
            session_id: SESSION_CUR_ID,
            idle_expires_at: "2026-12-30T20:00:00Z",
            absolute_expires_at: "2027-01-06T08:00:00Z",
          },
          meta: { request_id: "mock-me-200" },
        }),
      });
    });

    // Unauthenticated redirect to login with safe next.
    await page.goto("/settings/sessions");
    await expect(page).toHaveURL(/\/auth\/login\?next=\/settings\/sessions/);

    // Transient 502 on /auth/me must show retryable error instead of redirecting (M-03).
    await page.unroute("**/api/v1/auth/me");
    await page.route("**/api/v1/auth/me", async (route) => {
      await route.fulfill({
        status: 502,
        contentType: "application/json",
        body: JSON.stringify({
          success: false,
          error: { code: "BAD_GATEWAY", message: "Temporarily unavailable.", details: [] },
          meta: { request_id: "mock-me-502" },
        }),
      });
    });
    await page.goto("/settings/sessions");
    await expect(page.getByText("Unable to verify your session right now. Please retry.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
    await expect(page).toHaveURL(/\/settings\/sessions/);

    // Authenticated session management view.
    await page.unroute("**/api/v1/auth/me");
    await page.route("**/api/v1/auth/me", async (route) => {
      if (!authed) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({
            success: false,
            error: { code: "AUTH_SESSION_EXPIRED", message: "Expired.", details: [] },
            meta: { request_id: "mock-me-401" },
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: {
            id: "00000000-0000-4000-8000-000000000001",
            account_status: "ACTIVE",
            email_verified: true,
            session_id: SESSION_CUR_ID,
            idle_expires_at: "2026-12-30T20:00:00Z",
            absolute_expires_at: "2027-01-06T08:00:00Z",
          },
          meta: { request_id: "mock-me-200" },
        }),
      });
    });
    authed = true;
    await page.route("**/api/v1/auth/sessions", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: [
            {
              id: SESSION_CUR_ID,
              created_at: "2026-12-30T08:00:00Z",
              last_seen_at: "2026-12-30T08:20:00Z",
              idle_expires_at: "2026-12-30T20:20:00Z",
              absolute_expires_at: "2027-01-06T08:00:00Z",
              is_current: true,
            },
            {
              id: SESSION_OTHER_ID,
              created_at: "2026-12-29T18:00:00Z",
              last_seen_at: "2026-12-30T07:00:00Z",
              idle_expires_at: "2026-12-30T19:00:00Z",
              absolute_expires_at: "2027-01-05T18:00:00Z",
              is_current: false,
            },
          ],
          meta: { request_id: "mock-sessions" },
        }),
      });
    });

    await page.route(`**/api/v1/auth/sessions/${SESSION_OTHER_ID}`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { revoked: true },
          meta: { request_id: "mock-revoke-one" },
        }),
      });
    });

    await page.route("**/api/v1/auth/logout-all", async (route) => {
      authed = false;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { revoked_count: 1 },
          meta: { request_id: "mock-logout-all" },
        }),
      });
    });

    await page.goto("/settings/sessions");
    await expect(page.getByText("Current browser session")).toBeVisible();
    await expect(page.getByRole("button", { name: "Revoke" })).toBeVisible();
    await expectNoHorizontalOverflow(page);

    mkdirSync(VISUAL_DIR, { recursive: true });
    await page.screenshot({
      path: path.join(VISUAL_DIR, `sessions-${testInfo.project.name}.png`),
      fullPage: true,
    });

    // Revoke other session.
    await page.getByRole("button", { name: "Revoke" }).click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByText("Session revoked.").first()).toBeVisible();

    // Sign out of all devices.
    await page.getByRole("button", { name: "Sign out of all devices" }).click();
    await page.getByRole("button", { name: "Confirm sign out all" }).click();
    await expect(page).toHaveURL(/\/auth\/login\?reason=signed_out/);

    expect(pageErrors).toEqual([]);
  });

  test("logout-all and password reset invalidate two independent browser contexts (mocked store)", async ({
    browser,
  }, testInfo) => {
    // Run full multi-context scenario once on desktop viewport (avoids redundant runs).
    test.skip(
      testInfo.project.name !== "mocked-desktop-1280",
      "Multi-context session-store scenario runs on desktop viewport.",
    );

    const makeAuthRoutes = async (
      ctx: Awaited<ReturnType<typeof browser.newContext>>,
      sessionId: string,
      store: { live: Set<string>; resetTokenValid: boolean },
    ) => {
      await ctx.route("**/api/v1/auth/me", async (route) => {
        if (!store.live.has(sessionId)) {
          await route.fulfill({
            status: 401,
            contentType: "application/json",
            body: JSON.stringify({
              success: false,
              error: { code: "AUTH_SESSION_EXPIRED", message: "Expired.", details: [] },
              meta: { request_id: "mock-me-401" },
            }),
          });
          return;
        }
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: {
              id: "00000000-0000-4000-8000-000000000001",
              account_status: "ACTIVE",
              email_verified: true,
              session_id: sessionId,
              idle_expires_at: "2026-12-30T20:00:00Z",
              absolute_expires_at: "2027-01-06T08:00:00Z",
            },
            meta: { request_id: "mock-me-200" },
          }),
        });
      });

      await ctx.route("**/api/v1/auth/sessions", async (route) => {
        if (!store.live.has(sessionId)) {
          await route.fulfill({
            status: 401,
            contentType: "application/json",
            body: JSON.stringify({
              success: false,
              error: { code: "AUTH_SESSION_EXPIRED", message: "Expired.", details: [] },
              meta: { request_id: "mock-sess-401" },
            }),
          });
          return;
        }
        const items = Array.from(store.live).map((id) => ({
          id,
          created_at: "2026-12-30T08:00:00Z",
          last_seen_at: "2026-12-30T08:15:00Z",
          idle_expires_at: "2026-12-30T20:15:00Z",
          absolute_expires_at: "2027-01-06T08:00:00Z",
          is_current: id === sessionId,
        }));
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: items,
            meta: { request_id: "mock-sess-200" },
          }),
        });
      });

      await ctx.route("**/api/v1/auth/logout-all", async (route) => {
        const count = store.live.size;
        store.live.clear();
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: { revoked_count: count },
            meta: { request_id: "mock-logout-all" },
          }),
        });
      });

      await ctx.route("**/api/v1/auth/password/reset", async (route) => {
        if (!store.resetTokenValid) {
          await route.fulfill({
            status: 400,
            contentType: "application/json",
            body: JSON.stringify({
              success: false,
              error: { code: "AUTH_TOKEN_INVALID", message: "Invalid.", details: [] },
              meta: { request_id: "mock-reset-400" },
            }),
          });
          return;
        }
        store.resetTokenValid = false;
        store.live.clear();
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: { message: "Password updated." },
            meta: { request_id: "mock-reset-200" },
          }),
        });
      });
    };

    // Scenario 1: logout-all in Context A invalidates Context B on reload.
    const store1 = { live: new Set([SESSION_CUR_ID, SESSION_OTHER_ID]), resetTokenValid: true };
    const ctxA1 = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const ctxB1 = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    await makeAuthRoutes(ctxA1, SESSION_CUR_ID, store1);
    await makeAuthRoutes(ctxB1, SESSION_OTHER_ID, store1);
    const pageA1 = await ctxA1.newPage();
    const pageB1 = await ctxB1.newPage();

    await pageA1.goto("http://localhost:3000/settings/sessions");
    await pageB1.goto("http://localhost:3000/settings/sessions");
    await expect(pageA1.getByText("Current browser session")).toBeVisible();
    await expect(pageB1.getByText("Current browser session")).toBeVisible();

    await pageA1.getByRole("button", { name: "Sign out of all devices" }).click();
    await pageA1.getByRole("button", { name: "Confirm sign out all" }).click();
    await expect(pageA1).toHaveURL(/\/auth\/login\?reason=signed_out/);
    expect(store1.live.size).toBe(0);

    await pageB1.reload();
    await expect(pageB1).toHaveURL(/\/auth\/login\?next=\/settings\/sessions&reason=expired/);
    await ctxA1.close();
    await ctxB1.close();

    // Scenario 2: #token= password reset in Context A invalidates both Context A and Context B.
    const store2 = { live: new Set([SESSION_CUR_ID, SESSION_OTHER_ID]), resetTokenValid: true };
    const ctxA2 = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const ctxB2 = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    await makeAuthRoutes(ctxA2, SESSION_CUR_ID, store2);
    await makeAuthRoutes(ctxB2, SESSION_OTHER_ID, store2);
    const pageA2 = await ctxA2.newPage();
    const pageB2 = await ctxB2.newPage();

    await pageA2.goto("http://localhost:3000/settings/sessions");
    await pageB2.goto("http://localhost:3000/settings/sessions");
    await expect(pageA2.getByText("Current browser session")).toBeVisible();
    await expect(pageB2.getByText("Current browser session")).toBeVisible();

    await pageA2.goto(`http://localhost:3000/auth/reset-password#token=${SYNTHETIC_TOKEN}`);
    await expect(pageA2.getByLabel("New passphrase", { exact: true })).toBeVisible();
    expect(pageA2.url()).not.toContain("#token=");
    await pageA2.getByLabel("New passphrase", { exact: true }).fill("NewStrongPassphrase!2026");
    await pageA2.getByLabel("Confirm new passphrase").fill("NewStrongPassphrase!2026");
    await pageA2.getByRole("button", { name: "Update Passphrase" }).click();
    await expect(pageA2.getByText("Passphrase updated").first()).toBeVisible();
    expect(store2.live.size).toBe(0);

    await pageA2.goto("http://localhost:3000/settings/sessions");
    await expect(pageA2).toHaveURL(/\/auth\/login\?next=\/settings\/sessions&reason=expired/);
    await pageB2.reload();
    await expect(pageB2).toHaveURL(/\/auth\/login\?next=\/settings\/sessions&reason=expired/);
    await ctxA2.close();
    await ctxB2.close();
  });
});
