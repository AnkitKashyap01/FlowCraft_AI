import { createServer } from "node:http";
import { timingSafeEqual } from "node:crypto";
import { transform } from "./execute.js";

const token = Buffer.from(process.env.CODE_RUNNER_TOKEN ?? "");
const maxBytes = 1024 * 1024;

function respond(response, status, body) {
  response.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  response.end(JSON.stringify(body));
}

function validToken(header) {
  const value = Buffer.from(typeof header === "string" ? header : "");
  return token.length > 0 && value.length === token.length && timingSafeEqual(value, token);
}

createServer(async (request, response) => {
  if (request.method === "GET" && request.url === "/healthz") {
    return respond(response, 200, { status: "ok" });
  }
  if (request.method !== "POST" || request.url !== "/evaluate") {
    return respond(response, 404, { code: "not_found" });
  }
  if (!validToken(request.headers["x-runner-token"])) {
    return respond(response, 401, { code: "runner_unauthorized" });
  }
  let size = 0;
  const chunks = [];
  try {
    for await (const chunk of request) {
      size += chunk.length;
      if (size > maxBytes) {
        return respond(response, 413, { code: "code_input_too_large" });
      }
      chunks.push(chunk);
    }
    const payload = JSON.parse(Buffer.concat(chunks).toString("utf-8"));
    const result = await transform(payload);
    return respond(response, result.error ? 422 : 200, result);
  } catch {
    return respond(response, 400, { code: "invalid_code_request" });
  }
}).listen(Number(process.env.RUNNER_PORT ?? 8080), process.env.RUNNER_HOST ?? "0.0.0.0");
