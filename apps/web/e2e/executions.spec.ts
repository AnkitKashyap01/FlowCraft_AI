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

  await page.getByLabel("Workflow name").fill("Smoke run");
  await page.getByRole("button", { name: "Create workflow" }).click();
  await page.getByLabel("Node type").selectOption({ label: "Manual Trigger" });
  await page.getByRole("button", { name: "Add node" }).click();
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("All graph checks passed.")).toBeVisible();
  await page.getByLabel("Test input").fill('{"example": 10, "token": "should-be-redacted"}');
  await page.getByRole("button", { name: "Test saved draft" }).click();

  await expect(page.getByText("Run status Succeeded", { exact: true })).toBeVisible({ timeout: 20_000 });
  await page.getByText("manual_trigger_1 · Succeeded · main").click();
  await expect(page.locator(".run-node pre")).toContainText('"token": "[redacted]"');
  await expect(page.locator(".run-events li")).toHaveText([
    "Run queued", "Run started", "Node started · manual_trigger_1",
    "Node succeeded · manual_trigger_1", "Run succeeded",
  ]);
});
