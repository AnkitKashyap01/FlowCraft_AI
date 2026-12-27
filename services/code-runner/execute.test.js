import assert from "node:assert/strict";
import test from "node:test";
import { transform } from "./execute.js";

test("evaluates a JSON transformation without exposing app capabilities", async () => {
  const result = await transform({
    source: "function transform(input) { return { total: input.values.reduce((sum, value) => sum + value, 0), process: typeof process, fetch: typeof fetch }; }",
    input: { values: [1, 2, 3] },
    timeout_ms: 1_000,
  });
  assert.deepEqual(result, { result: { total: 6, process: "undefined", fetch: "undefined" } });
});

test("interrupts a non-terminating transformation", async () => {
  const result = await transform({ source: "() => { while (true) {} }", input: null, timeout_ms: 20 });
  assert.equal(result.error.code, "code_timeout");
});

test("bounds output and handles invalid results", async () => {
  assert.equal((await transform({
    source: "() => 'a'.repeat(200000)", input: null, timeout_ms: 1_000,
  })).error.code, "code_output_too_large");
  assert.equal((await transform({
    source: "() => undefined", input: null, timeout_ms: 1_000,
  })).error.code, "invalid_code_result");
});
