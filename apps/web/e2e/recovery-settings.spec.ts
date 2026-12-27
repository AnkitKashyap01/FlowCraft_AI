import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const trigger = { id: "start", type: "manual_trigger", version: 1, config: {} };
const broken = { id: "process", type: "code", version: 1,
  config: { input: { $ref: "start.payload" }, source: 'input => { throw new Error("Demo failure"); }' } };
const edge = { from: "start", to: "process", port: "main" };
const layout = { start: { x: 0, y: 120 }, process: { x: 270, y: 120 } };

async function workspace(page: Page) {
  const suffix = Date.now() + "-" + Math.random().toString(36).slice(2, 6);
  await page.goto("/");
  await page.getByRole("button", { name: "Create a workspace" }).click();
  await page.getByLabel("Your name").fill("Recovery owner");
  await page.getByLabel("Workspace name").fill("Recovery " + suffix);
  await page.getByLabel("Email", { exact: true }).fill(`recovery-${suffix}@example.com`);
  await page.getByLabel("Password").fill("test-passphrase-only");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Workflows", exact: true })).toBeVisible();
  const api = (process.env.PLAYWRIGHT_API_URL ?? "http://localhost:8000") + "/api/v1";
  const session = await (await page.request.get(api + "/auth/session")).json();
  const [ws] = await (await page.request.get(api + "/workspaces")).json();
  const base = api + "/workspaces/" + ws.id;
  const headers = { "X-CSRF-Token": session.csrf_token };
  async function create(name: string, graph: object) {
    const response = await page.request.post(base + "/workflows", { headers, data: { name, graph } });
    expect(response.ok(), await response.text()).toBeTruthy();
    const { id } = await response.json();
    return { id, path: base + "/workflows/" + id, url: `/?workspace=${ws.id}&workflow=${id}#/workflows` };
  }
  return { base, headers, create };
}

test("replays historical input and retries from the original and corrected revisions", async ({ page }) => {
  const { create, headers } = await workspace(page);
  const graph = { nodes: [trigger, broken], edges: [edge], layout };
  const workflow = await create("Recovery walkthrough", graph);
  await page.goto(workflow.url);
  await page.getByRole("button", { name: "Show run activity" }).click();
  await page.getByLabel("Test input").fill('{"amount":25,"token":"test-data-only"}');
  await page.getByRole("button", { name: "Test saved draft" }).click();
  await expect(page.getByText("Run status Failed", { exact: true })).toBeVisible({ timeout: 15000 });
  await page.getByRole("button", { name: "Debug in editor" }).click();
  await expect(page.getByLabel("Test input")).toHaveValue(/"token": "\[redacted\]"/);
  await page.getByRole("button", { name: "Test saved draft" }).click();
  await expect(page.getByRole("button", { name: /Historical replay/ })).toBeVisible();
  await expect(page.getByText("Run status Failed", { exact: true })).toBeVisible({ timeout: 15000 });
  await page.getByText("Retry execution", { exact: true }).click();
  await page.getByRole("button", { name: "Retry original revision" }).click();
  await expect(page.getByRole("button", { name: "Retry · Revision 1", exact: true })).toBeVisible();
  await expect(page.getByText("Run status Failed", { exact: true })).toBeVisible({ timeout: 15000 });
  await expect(page.locator(".run-events")).toContainText("Node result reused");

  const fixed = { ...broken, config: { ...broken.config, source: "input => ({ amount: input.amount, original: input.token === 'test-data-only' })" } };
  const edit = await page.request.patch(workflow.path, { headers, data: {
    expected_revision: 1, graph: { ...graph, nodes: [trigger, fixed] },
  } });
  expect(edit.ok(), await edit.text()).toBeTruthy();
  await page.reload();
  await page.getByRole("navigation", { name: "Workflow views" }).getByRole("button", { name: "Executions" }).click();
  await page.getByRole("button", { name: "Retry · Revision 1", exact: true }).click();
  await expect(page.getByText("Run status Failed", { exact: true })).toBeVisible();
  await page.getByText("Retry execution", { exact: true }).click();
  await page.getByRole("button", { name: "Retry current saved revision" }).click();
  await expect(page.getByText("Run status Succeeded", { exact: true })).toBeVisible({ timeout: 15000 });
  await page.locator(".run-node").filter({ hasText: "process · Succeeded" }).locator("summary").click();
  await expect(page.locator(".run-node").filter({ hasText: "process · Succeeded" }).locator("pre").last())
    .toContainText('"original": true');
});

test("persists sticky notes and bypasses a disabled action until it is enabled again", async ({ page }) => {
  const { create } = await workspace(page);
  const workflow = await create("Documented graph", { nodes: [trigger, broken], edges: [edge], layout });
  await page.goto(workflow.url);
  await page.getByRole("button", { name: "Add sticky note", exact: true }).click();
  const note = page.getByRole("dialog", { name: "Sticky note" });
  await note.getByLabel("Note text").fill("Optional order processing");
  await note.getByLabel("Note color").selectOption("mint");
  await note.getByRole("button", { name: "Save note" }).click();
  await page.locator('.react-flow__node[data-id="process"] .node-heading').click();
  await page.getByRole("button", { name: "Disable step", exact: true }).click();
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.locator(".canvas-note-mint")).toHaveText("Optional order processing");
  await expect(page.locator('.react-flow__node[data-id="process"] .node-disabled')).toBeVisible();
  await page.getByRole("button", { name: "Execute workflow" }).click();
  await expect(page.getByText("Run status Succeeded", { exact: true })).toBeVisible({ timeout: 15000 });
  await expect(page.locator(".run-events")).toContainText("Node disabled");
  await expect(page.locator(".run-node")).toHaveCount(2);
  await page.locator('.react-flow__node[data-id="process"] .node-heading').click();
  await page.getByRole("button", { name: "Enable step", exact: true }).click();
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByRole("button", { name: "Execute workflow" })).toBeEnabled();
  await page.getByRole("button", { name: "Execute workflow" }).click();
  await expect(page.getByText("Run status Failed", { exact: true })).toBeVisible({ timeout: 15000 });
});

test("enforces the published timeout and data policy and runs the error workflow", async ({ page }) => {
  const { create, headers, base } = await workspace(page);
  const handler = await create("Failure notification", { nodes: [trigger] });
  expect((await page.request.post(handler.path + "/publish", { headers, data: { expected_revision: 1 } })).ok()).toBeTruthy();
  const wait = { id: "process", type: "wait", version: 1, config: { mode: "duration", seconds: 20 } };
  const workflow = await create("Timed workflow", { nodes: [trigger, wait], edges: [edge], layout });
  await page.goto(workflow.url);
  await page.getByRole("button", { name: "Workflow options" }).click();
  await page.getByRole("button", { name: "Workflow settings", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "Workflow settings" });
  await settings.getByLabel("Workflow timezone").fill("Asia/Kolkata");
  await settings.getByLabel("Run timeout in seconds").fill("2");
  await settings.getByLabel("Error workflow").selectOption(handler.id);
  await settings.getByLabel("Keep reusable execution data").selectOption("none");
  await settings.getByRole("button", { name: "Apply settings to draft" }).click();
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  await expect(page.getByText("Published revision 2.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Show run activity" }).click();
  await page.getByRole("button", { name: "Run published version" }).click();
  await expect(page.getByText("This workflow reached its configured time limit.")).toBeVisible({ timeout: 15000 });
  await expect(page.locator(".run-events")).toContainText("Error workflow queued");
  await expect(page.getByRole("button", { name: "Debug in editor" })).toHaveCount(0);
  await expect(page.getByText("Retry execution", { exact: true })).toHaveCount(0);
  await expect.poll(async () => {
    const response = await page.request.get(base + "/runs?workflow_id=" + handler.id);
    const { items } = await response.json();
    return items[0]?.status;
  }, { timeout: 15000 }).toBe("succeeded");
});
