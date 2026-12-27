import { createServer } from "node:http";

createServer((request, response) => {
  const healthy = request.method === "GET" && request.url === "/healthz";
  response.writeHead(healthy ? 200 : 404, { "Content-Type": "application/json" });
  response.end(JSON.stringify(healthy ? { status: "ok" } : { code: "not_found" }));
}).listen(8080, "0.0.0.0");
