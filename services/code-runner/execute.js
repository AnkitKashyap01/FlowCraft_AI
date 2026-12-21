import { getQuickJS, shouldInterruptAfterDeadline } from "quickjs-emscripten";

const MAX_OUTPUT_BYTES = 128 * 1024;
const MEMORY_LIMIT = 16 * 1024 * 1024;

export async function transform({ source, input, timeout_ms: timeout }) {
  if (typeof source !== "string" || !source.trim() || source.length > 32_000 ||
      !Number.isInteger(timeout) || timeout < 1 || timeout > 5_000) {
    return { error: { code: "invalid_code_configuration", message: "Provide a function and a timeout of 1 to 5000 ms." } };
  }
  const quickJS = await getQuickJS();
  const runtime = quickJS.newRuntime();
  const deadline = Date.now() + timeout;
  runtime.setMemoryLimit(MEMORY_LIMIT);
  runtime.setMaxStackSize(256 * 1024);
  runtime.setInterruptHandler(shouldInterruptAfterDeadline(deadline));
  const context = runtime.newContext();
  try {
    const inputLiteral = JSON.stringify(JSON.stringify(input ?? null));
    const transformSource = source.trim().replace(/;\s*$/, "");
    const evaluation = context.evalCode(
      `"use strict"; JSON.stringify((${transformSource})(JSON.parse(${inputLiteral})))`,
      "workflow-transform.js",
    );
    if (evaluation.error) {
      evaluation.error.dispose();
      return { error: Date.now() >= deadline
        ? { code: "code_timeout", message: "The transformation exceeded its time limit." }
        : { code: "code_execution_failed", message: "The transformation failed within its execution limits." } };
    }
    const value = evaluation.value;
    try {
      if (context.typeof(value) !== "string") {
        return { error: { code: "invalid_code_result", message: "The transformation must return a JSON value." } };
      }
      const json = context.getString(value);
      if (Buffer.byteLength(json) > MAX_OUTPUT_BYTES) {
        return { error: { code: "code_output_too_large", message: "The transformation exceeded the output limit." } };
      }
      return { result: JSON.parse(json) };
    } finally {
      value.dispose();
    }
  } finally {
    context.dispose();
    runtime.dispose();
  }
}
