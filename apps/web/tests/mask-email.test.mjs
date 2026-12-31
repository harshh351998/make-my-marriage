import assert from "node:assert/strict";
import test from "node:test";
import { maskEmailForDisplay } from "../src/components/auth/mask-email.ts";

test("maskEmailForDisplay masks local part safely while keeping domain readable", () => {
  assert.equal(maskEmailForDisplay("aarav.mehta@example.com"), "a***a@example.com");
  assert.equal(maskEmailForDisplay("smoke@example.test"), "s***e@example.test");
  assert.equal(maskEmailForDisplay("ab@example.com"), "a***@example.com");
  assert.equal(maskEmailForDisplay("a@example.com"), "a***@example.com");
  assert.equal(maskEmailForDisplay("  priya@example.in  "), "p***a@example.in");
  assert.equal(maskEmailForDisplay("not-an-email"), "not-an-email");
});
