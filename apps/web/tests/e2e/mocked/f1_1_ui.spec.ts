import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

const VISUAL_DIR = path.resolve(process.cwd(), "visual-review");
const GENERIC_MSG = "If the account is eligible, a verification code and link have been sent.";
const SYNTHETIC_TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde";

function watchClientErrors(page: Page): { consoleErrors: string[]; pageErrors: string[] } {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      // Unauthenticated AuthProvider /auth/me probe returns standard HTTP 401.
      if (msg.text().includes("status of 401")) {
        return;
      }
      consoleErrors.push(msg.text());
    }
  });
  page.on("pageerror", (err) => {
    pageErrors.push(err.message);
  });
  return { consoleErrors, pageErrors };
}

async function mockUnauthMe(page: Page): Promise<void> {
  await page.route("**/api/v1/auth/me", async (route) => {
    await route.fulfill({
      status: 401,
      contentType: "application/json",
      body: JSON.stringify({
        success: false,
        error: { code: "AUTH_SESSION_EXPIRED", message: "Expired.", details: [] },
        meta: { request_id: "mock-me-401" },
      }),
    });
  });
}

async function expectNoHorizontalOverflow(page: Page): Promise<void> {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
  expect(metrics.scrollWidth).toBeLessThanOrEqual(metrics.clientWidth);
}

test.describe("F1.1 mocked UI, responsive layout & keyboard checks", () => {
  test("home shell renders cleanly with no nested interactive elements and captures screenshot", async ({
    page,
  }, testInfo) => {
    const errors = watchClientErrors(page);
    await mockUnauthMe(page);
    await page.goto("/");
    await expect(page.getByRole("link", { name: "Make My Marriage" })).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toContainText("every ceremony");
    await expectNoHorizontalOverflow(page);

    const nestedCount = await page.evaluate(
      () => document.querySelectorAll("a button, button a").length,
    );
    expect(nestedCount).toBe(0);

    mkdirSync(VISUAL_DIR, { recursive: true });
    await page.screenshot({
      path: path.join(VISUAL_DIR, `home-${testInfo.project.name}.png`),
      fullPage: true,
    });

    expect(errors.pageErrors).toEqual([]);
    expect(errors.consoleErrors).toEqual([]);
  });

  test("keyboard focus visibility and mobile drawer Escape behavior", async ({ page }, testInfo) => {
    await page.goto("/");

    // Keyboard tab focus must produce a visible focus outline/style.
    await page.keyboard.press("Tab");
    const focusedTag = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el) return null;
      const style = window.getComputedStyle(el);
      return {
        tag: el.tagName,
        outlineStyle: style.outlineStyle,
        outlineWidth: style.outlineWidth,
      };
    });
    expect(focusedTag).not.toBeNull();
    expect(focusedTag?.outlineStyle).not.toBe("none");

    if (
      testInfo.project.name === "mocked-mobile-375" ||
      testInfo.project.name === "mocked-tablet-768"
    ) {
      const toggle = page.getByRole("button", { name: "Open navigation menu" });
      await expect(toggle).toBeVisible();
      await expect(toggle).toHaveAttribute("aria-expanded", "false");
      await expect(toggle).toHaveAttribute("aria-controls", "mobile-navigation");

      await toggle.click();
      const closeToggle = page.getByRole("button", { name: "Close navigation menu" });
      await expect(closeToggle).toHaveAttribute("aria-expanded", "true");
      await expect(page.locator("#mobile-navigation")).toBeVisible();

      mkdirSync(VISUAL_DIR, { recursive: true });
      await page.screenshot({
        path: path.join(VISUAL_DIR, `mobile-nav-open-${testInfo.project.name}.png`),
        fullPage: false,
      });

      await page.keyboard.press("Escape");
      const reopenedToggle = page.getByRole("button", { name: "Open navigation menu" });
      await expect(reopenedToggle).toHaveAttribute("aria-expanded", "false");
      await expect(page.locator("#mobile-navigation")).toBeHidden();
      await expect(reopenedToggle).toBeFocused();
    }
  });

  test("registration validation, visibility toggle, pending state, duplicate parity & resend", async ({
    page,
  }, testInfo) => {
    const errors = watchClientErrors(page);
    let registerCalls = 0;
    let resendCalls = 0;

    await page.route("**/api/v1/auth/register", async (route) => {
      registerCalls += 1;
      await route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { message: GENERIC_MSG },
          meta: { request_id: `mock-reg-${registerCalls}` },
        }),
      });
    });

    await page.route("**/api/v1/auth/email/resend", async (route) => {
      resendCalls += 1;
      if (resendCalls === 1) {
        await route.fulfill({
          status: 202,
          contentType: "application/json",
          body: JSON.stringify({
            success: true,
            data: { message: GENERIC_MSG },
            meta: { request_id: "mock-resend-1" },
          }),
        });
        return;
      }
      await route.fulfill({
        status: 429,
        contentType: "application/json",
        headers: { "Retry-After": "60" },
        body: JSON.stringify({
          success: false,
          error: {
            code: "RATE_LIMITED",
            message: "Too many requests. Please try again later.",
            details: [],
          },
          meta: { request_id: "mock-resend-429" },
        }),
      });
    });

    await page.goto("/auth/register");
    await expectNoHorizontalOverflow(page);

    mkdirSync(VISUAL_DIR, { recursive: true });
    await page.screenshot({
      path: path.join(VISUAL_DIR, `register-${testInfo.project.name}.png`),
      fullPage: true,
    });

    // Empty submit -> inline errors, zero network requests.
    await page.getByRole("button", { name: "Create Account" }).click();
    await expect(page.getByText("Enter your full name or preferred display name.")).toBeVisible();
    await expect(page.getByText("Enter your email address.")).toBeVisible();
    await expect(page.getByText("Create a passphrase for your account.")).toBeVisible();
    await expect(page.getByText("Confirm your passphrase.")).toBeVisible();
    expect(registerCalls).toBe(0);

    // Invalid email + short password + mismatched confirm -> inline errors.
    await page.getByLabel("Full name").fill("Mock Tester");
    await page.getByLabel("Email address").fill("bad-email");
    await page.getByLabel("Passphrase", { exact: true }).fill("short");
    await page.getByLabel("Confirm passphrase", { exact: true }).fill("different");
    await page.getByRole("button", { name: "Create Account" }).click();
    await expect(page.getByText("Enter a valid email address.")).toBeVisible();
    await expect(page.getByText("Passphrase must be at least 12 characters.")).toBeVisible();
    await expect(page.getByText("Passphrases do not match.")).toBeVisible();
    expect(registerCalls).toBe(0);

    // Toggle password visibility.
    const pwInput = page.getByLabel("Passphrase", { exact: true });
    await expect(pwInput).toHaveAttribute("type", "password");
    await page.getByRole("button", { name: "Show password" }).first().click();
    await expect(pwInput).toHaveAttribute("type", "text");
    await page.getByRole("button", { name: "Hide password" }).first().click();
    await expect(pwInput).toHaveAttribute("type", "password");

    // D-01: changing Passphrase with EMPTY Confirm does NOT show mismatch prematurely.
    await page.getByLabel("Confirm passphrase", { exact: true }).fill("");
    await page.getByLabel("Passphrase", { exact: true }).fill("MockPassphrase!2026");
    await page.getByLabel("Passphrase", { exact: true }).blur();
    await expect(page.getByText("Passphrases do not match.")).toBeHidden();

    // D-01: changing Passphrase AFTER Confirm is filled revalidates mismatch on blur.
    await page.getByLabel("Confirm passphrase", { exact: true }).fill("MockPassphrase!2026");
    await page.getByLabel("Passphrase", { exact: true }).fill("ChangedPassphrase!2026");
    await page.getByLabel("Passphrase", { exact: true }).blur();
    await expect(page.getByText("Passphrases do not match.")).toBeVisible();
    await page.getByLabel("Passphrase", { exact: true }).fill("MockPassphrase!2026");
    await expect(page.getByText("Passphrases do not match.")).toBeHidden();

    // Valid registration -> generic 202 pending state with OTP input & countdown button.
    await page.getByLabel("Email address").fill("mock-user@example.test");
    await page.getByLabel("Passphrase", { exact: true }).fill("MockPassphrase!2026");
    await page.getByLabel("Confirm passphrase", { exact: true }).fill("MockPassphrase!2026");
    await page.getByRole("button", { name: "Create Account" }).click();
    await expect(page.getByText("Check your inbox.")).toBeVisible();
    await expect(page.getByText("Verification requested")).toBeVisible();
    await expect(page.getByText("m***r@example.test")).toBeVisible();
    await expect(page.getByText("Option 1:")).toBeVisible();
    await expect(page.getByText("Option 2:")).toBeVisible();
    await expect(page.getByText(/spam or junk folder/i)).toBeVisible();
    await expect(page.getByText(GENERIC_MSG).first()).toBeVisible();
    await expect(page.getByLabel("Digit 1 of 6")).toBeVisible();
    await expect(
      page.getByRole("button", { name: /Resend code and verification link/ }),
    ).toBeDisabled();
    await expect(
      page.getByText("For security, you can request a new code and link once every 60 seconds."),
    ).toBeVisible();
    expect(registerCalls).toBe(1);

    // Duplicate email produces the exact same generic message.
    await page.getByRole("button", { name: "Use a different email" }).click();
    await page.getByLabel("Passphrase", { exact: true }).fill("MockPassphrase!2026");
    await page.getByLabel("Confirm passphrase", { exact: true }).fill("MockPassphrase!2026");
    await page.getByRole("button", { name: "Create Account" }).click();
    await expect(page.getByText("Check your inbox.")).toBeVisible();
    await expect(page.getByText(GENERIC_MSG).first()).toBeVisible();
    expect(registerCalls).toBe(2);

    // Verify 6-digit OTP flow succeeds -> active banner, updated heading, no stale footer, Sign In CTA.
    await page.route("**/api/v1/auth/email/verify-otp", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { account_status: "ACTIVE", email_verified: true },
          meta: { request_id: "mock-otp-ok" },
        }),
      });
    });
    await page.getByLabel("Digit 1 of 6").fill("123456");
    await page.getByRole("button", { name: "Verify Code" }).click();
    await expect(page.getByText("Your account is ready.")).toBeVisible();
    await expect(page.getByText("Already registered?")).toBeHidden();
    await expect(page.getByText("Email verified — your account is now active.")).toBeVisible();
    await expect(page.getByRole("link", { name: "Sign In" }).last()).toBeVisible();

    expect(errors.pageErrors).toEqual([]);
  });

  test("verification success (#token= fragment), URL strip, invalid state & Referrer-Policy", async ({
    page,
  }, testInfo) => {
    const errors = watchClientErrors(page);

    // 1. Success flow + #token= fragment stripped from URL bar + Referrer-Policy header.
    await page.route("**/api/v1/auth/email/verify", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          data: { account_status: "ACTIVE", email_verified: true },
          meta: { request_id: "mock-verify-ok" },
        }),
      });
    });

    const okResponse = await page.goto(`/auth/verify-email#token=${SYNTHETIC_TOKEN}`);
    expect(okResponse?.headers()["referrer-policy"]).toBe("no-referrer");
    await expect(page.getByText("Email verified — your account is now active.")).toBeVisible();
    await expect(page.getByRole("link", { name: "Sign In" }).last()).toBeVisible();
    expect(page.url()).not.toContain("token=");
    await expectNoHorizontalOverflow(page);

    mkdirSync(VISUAL_DIR, { recursive: true });
    await page.screenshot({
      path: path.join(VISUAL_DIR, `verify-success-${testInfo.project.name}.png`),
      fullPage: true,
    });

    // 2. Expired / replayed token -> safe error UI + OTP & resend form.
    await page.unroute("**/api/v1/auth/email/verify");
    await page.route("**/api/v1/auth/email/verify", async (route) => {
      await route.fulfill({
        status: 400,
        contentType: "application/json",
        body: JSON.stringify({
          success: false,
          error: {
            code: "AUTH_TOKEN_INVALID",
            message: "The verification link is invalid or has expired.",
            details: [],
          },
          meta: { request_id: "mock-verify-bad" },
        }),
      });
    });

    await page.goto("about:blank");
    await page.goto(`/auth/verify-email#token=${SYNTHETIC_TOKEN}`);
    await expect(page.getByText("Verification unavailable")).toBeVisible();
    expect(page.url()).not.toContain("token=");
    await expect(page.getByRole("button", { name: "Verify Code" })).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Resend code and verification link" }),
    ).toBeVisible();
    await expectNoHorizontalOverflow(page);

    expect(errors.pageErrors).toEqual([]);
  });

  test("reduced-motion preference loads landing page cleanly without errors", async ({
    browser,
  }) => {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 800 },
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    const errors = watchClientErrors(page);
    await mockUnauthMe(page);
    await page.goto("http://localhost:3000/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    expect(errors.pageErrors).toEqual([]);
    expect(errors.consoleErrors).toEqual([]);
    await context.close();
  });
});
