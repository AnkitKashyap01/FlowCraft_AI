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

  await page.getByLabel("Workflow name").fill("Sample graph");
  await page.getByRole("button", { name: "Create workflow" }).click();
  await page.getByLabel("Node type").selectOption({ label: "Manual Trigger" });
  await page.getByRole("button", { name: "Add node" }).click();
  await page.getByLabel("Node type").selectOption({ label: "Set Fields" });
  await page.getByRole("button", { name: "Add node" }).click();
  await page.getByLabel("Fields", { exact: true }).fill('{"received": {"$ref": "manual_trigger_1.payload"}}');

  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Connect this node to the trigger.")).toBeVisible();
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
});
