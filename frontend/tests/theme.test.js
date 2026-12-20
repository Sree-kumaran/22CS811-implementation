import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { resolveInitialTheme } from "../src/hooks/useTheme.js";

describe("theme resolution", () => {
  it("uses stored light or dark preference when valid", () => {
    assert.equal(resolveInitialTheme("dark", false), "dark");
    assert.equal(resolveInitialTheme("light", true), "light");
  });

  it("falls back to OS preference when storage is empty or invalid", () => {
    assert.equal(resolveInitialTheme(null, true), "dark");
    assert.equal(resolveInitialTheme(null, false), "light");
    assert.equal(resolveInitialTheme("invalid", true), "dark");
  });
});
