import { expect, test } from "@playwright/test";

test("runs a saved trigger and shows ordered, redacted results", async ({ page }) => {
  const suffix = Date.now();
  await page.goto("/");
  await page.getByRole("button", { name: "Create a workspace" }).click();
  await page.getByLabel("Your name").fill("Run owner");
  await page.getByLabel("Workspace name").fill(`Runs ${suffix}`);
  await page.getByLabel("Email", { exact: true }).fill(`run-${suffix}@example.com`);
  await page.getByLabel("Password").fill("test-passphrase-only");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();

  await page.getByRole("button", { name: "New workflow", exact: true }).first().click();
  await page.getByLabel("Workflow name").fill("Smoke run");
  await page.getByRole("button", { name: "Create workflow" }).click();
  await page.getByRole("button", { name: "Add node", exact: true }).click();
  await page.getByRole("button", { name: "All", exact: true }).click();
  await page.getByRole("searchbox", { name: "Search nodes" }).fill("Manual Trigger");
  await page.getByRole("searchbox", { name: "Search nodes" }).press("Enter");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("All graph checks passed.")).toBeVisible();
  await page.getByRole("button", { name: "Show run activity" }).click();
  await page.getByLabel("Test input").fill('{"example": 10, "token": "should-be-redacted"}');
  await page.getByRole("button", { name: "Test saved draft" }).click();

  await expect(page.getByText("Run status Succeeded", { exact: true })).toBeVisible({ timeout: 20_000 });
  await page.getByText("manual_trigger_1 · Succeeded · main").click();
  await expect(page.locator(".run-node pre").first()).toContainText('"token": "[redacted]"');
  await expect(page.locator(".run-events li")).toHaveText([
    "Run queued", "Run started", "Node started · Manual Trigger",
    "Node succeeded · Manual Trigger", "Run succeeded",
  ]);
});

test("keeps branch runs on the canvas and supports pinned data in step tests", async ({ page }) => {
  const suffix = Date.now();
  const api = process.env.PLAYWRIGHT_API_URL ?? "http://localhost:8000";
  await page.goto("/");
  await page.getByRole("button", { name: "Create a workspace" }).click();
  await page.getByLabel("Your name").fill("Branch owner");
  await page.getByLabel("Workspace name").fill(`Branch test ${suffix}`);
  await page.getByLabel("Email", { exact: true }).fill(`branch-${suffix}@example.com`);
  await page.getByLabel("Password").fill("test-passphrase-only");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Workflows", exact: true })).toBeVisible();

  const session = await (await page.request.get(api + "/api/v1/auth/session")).json();
  const [workspace] = await (await page.request.get(api + "/api/v1/workspaces")).json();
  const response = await page.request.post(`${api}/api/v1/workspaces/${workspace.id}/workflows`, {
    headers: { "X-CSRF-Token": session.csrf_token },
    data: { name: "Branch routes", graph: {
      nodes: [
        { id: "start", type: "manual_trigger", version: 1, config: {} },
        { id: "decision", type: "if", version: 1, config: { condition: { op: "eq", left: true, right: true } } },
        { id: "yes", type: "set_fields", version: 1, config: { fields: { result: "yes" } } },
        { id: "no", type: "set_fields", version: 1, config: { fields: { result: "no" } } },
      ],
      edges: [
        { from: "start", to: "decision", port: "main" },
        { from: "decision", to: "yes", port: "true" },
        { from: "decision", to: "no", port: "false" },
      ],
      layout: { start: { x: 0, y: 100 }, decision: { x: 260, y: 100 },
        yes: { x: 520, y: 0 }, no: { x: 520, y: 220 } },
    } },
  });
  expect(response.ok()).toBeTruthy();
  const { id } = await response.json();
  await page.goto(`/?workspace=${workspace.id}&workflow=${id}#/workflows`);
  const canvas = page.getByRole("region", { name: "Workflow canvas" });
  await page.getByRole("button", { name: "Execute workflow", exact: true }).click();
  await expect(page.getByText("Run status Succeeded", { exact: true })).toBeVisible({ timeout: 15000 });
  await expect(canvas).toBeVisible();
  await expect(canvas.locator('[data-id="decision/true/yes"]')).toHaveClass(/edge-ran/);
  await expect(canvas.locator('[data-id="decision/false/no"]')).not.toHaveClass(/edge-ran/);
  await canvas.getByRole("button", { name: "Add step after If, error output", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Connect a step", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Close node picker", exact: true }).click();

  await canvas.locator('[data-id="start"] .node-heading').dblclick();
  let dialog = page.getByRole("dialog");
  await dialog.getByText("Pin test data", { exact: true }).click();
  await dialog.getByLabel("Test output JSON").fill('{"payload":{"source":"pinned"}}');
  await dialog.getByRole("button", { name: "Pin output", exact: true }).click();
  await dialog.getByRole("button", { name: "Save step changes" }).click();
  await expect(dialog.getByRole("button", { name: "Execute step" })).toBeEnabled();
  await dialog.getByRole("button", { name: "Close dialog" }).click();

  await canvas.locator('[data-id="decision"] .node-heading').dblclick();
  dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Execute step", exact: true }).click();
  await expect(page.getByRole("button", { name: /Step test · If/ })).toBeVisible();
  await expect(page.locator(".run-events")).toContainText("Run succeeded", { timeout: 15000 });
  await expect(page.locator(".run-events")).toContainText("Node used pinned data");
  await expect(page.locator(".run-node")).toHaveCount(2);
  await canvas.locator('[data-id="decision"] .node-heading').dblclick();
  await expect(page.getByRole("dialog").getByText('"source": "pinned"', { exact: false }).first()).toBeVisible();
});
