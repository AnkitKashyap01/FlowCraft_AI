import { expect, test } from "@playwright/test";

test("connects nodes in a saved draft and publishes an immutable version", async ({ page }) => {
  const suffix = Date.now();
  await page.goto("/");
  await page.getByRole("button", { name: "Create a workspace" }).click();
  await page.getByLabel("Your name").fill("Canvas owner");
  await page.getByLabel("Workspace name").fill(`Canvas ${suffix}`);
  await page.getByLabel("Email", { exact: true }).fill(`canvas-${suffix}@example.com`);
  await page.getByLabel("Password").fill("test-passphrase-only");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();

  await page.getByRole("button", { name: "New workflow", exact: true }).first().click();
  await page.getByLabel("Workflow name").fill("Sample graph");
  await page.getByRole("button", { name: "Create workflow" }).click();
  await page.getByRole("button", { name: "Add node", exact: true }).click();
  await page.getByRole("button", { name: "All", exact: true }).click();
  await page.getByRole("searchbox", { name: "Search nodes" }).fill("Manual Trigger");
  await page.getByRole("searchbox", { name: "Search nodes" }).press("Enter");
  await page.getByRole("button", { name: "Add node", exact: true }).click();
  await page.getByRole("button", { name: "All", exact: true }).click();
  await page.getByRole("searchbox", { name: "Search nodes" }).fill("Set Fields");
  await page.getByRole("searchbox", { name: "Search nodes" }).press("Enter");
  await page.getByLabel("Fields", { exact: true }).fill('{"received": {"$ref": "manual_trigger_1.payload"}}');

  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.locator(".validation-results").getByText("Connect this node to the trigger.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Publish", exact: true })).toBeDisabled();
  await page.getByText("Connections between nodes", { exact: true }).click();
  await page.getByLabel("From node").selectOption("manual_trigger_1");
  await page.getByLabel("To node").selectOption("set_fields_1");
  await page.getByRole("button", { name: "Connect nodes" }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(1);
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("All graph checks passed.")).toBeVisible();
  await page.getByRole("button", { name: "Reload saved draft" }).click();
  await expect(page.getByRole("button", { name: "Remove connection" })).toHaveCount(1);
  await expect(page.locator(".react-flow__edge")).toHaveCount(1);
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  await expect(page.getByText("Published revision 3.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Published versions" })).toBeVisible();

  const trigger = page.locator('.react-flow__node[data-id="manual_trigger_1"]');
  const transform = page.locator('.react-flow__node[data-id="set_fields_1"]');
  await page.getByRole("region", { name: "Workflow canvas" }).scrollIntoViewIfNeeded();
  await page.getByRole("button", { name: "Fit View" }).click();
  await trigger.locator(".node-heading").click();
  await transform.locator(".node-heading").click({ modifiers: ["Shift"] });
  await expect(page.locator(".react-flow__node.selected")).toHaveCount(2);

  const handle = await trigger.locator(".react-flow__handle.source").boundingBox();
  const canvas = await page.getByRole("region", { name: "Workflow canvas" }).boundingBox();
  expect(handle && canvas).toBeTruthy();
  await page.mouse.move(handle!.x + handle!.width / 2, handle!.y + handle!.height / 2);
  await page.mouse.down();
  await page.mouse.move(canvas!.x + canvas!.width * 0.6, canvas!.y + canvas!.height * 0.75, { steps: 16 });
  await page.mouse.up();
  await expect(page.getByRole("heading", { name: "Connect a step" })).toBeVisible();
  await page.getByRole("searchbox", { name: "Search nodes" }).fill("Set Fields");
  await page.getByRole("searchbox", { name: "Search nodes" }).press("Enter");
  await expect(page.locator(".react-flow__edge")).toHaveCount(2);
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(1);
  await page.getByRole("button", { name: "Redo", exact: true }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(2);

  page.once("dialog", (dialog) => dialog.dismiss());
  await page.getByRole("button", { name: "Reload saved draft" }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(2);
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Reload saved draft" }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(1);

  await page.reload();
  await expect(page.getByRole("heading", { name: "Sample graph", exact: true })).toBeVisible();
  await expect(page.locator(".react-flow__edge")).toHaveCount(1);
  await page.getByRole("button", { name: "Workflow options" }).click();
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Import JSON" }).click();
  page.once("dialog", (dialog) => dialog.accept());
  await (await chooser).setFiles({
    name: "empty-graph.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({ schema_version: 1, nodes: [], edges: [] })),
  });
  await expect(page.getByRole("heading", { name: "Add your first step" })).toBeVisible();
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(page.locator(".react-flow__edge")).toHaveCount(1);
});
