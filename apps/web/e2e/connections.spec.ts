import { expect, test } from "@playwright/test";

test("retains a connection setup requirement in the same draft", async ({ page }) => {
  const suffix = Date.now();
  await page.goto("/");
  await page.getByRole("button", { name: "Create a workspace" }).click();
  await page.getByLabel("Your name").fill("Connection owner");
  await page.getByLabel("Workspace name").fill(`Accounts ${suffix}`);
  await page.getByLabel("Email", { exact: true }).fill(`accounts-${suffix}@example.com`);
  await page.getByLabel("Password").fill("test-passphrase-only");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();
  await page.locator(".connections-panel > summary").click();
  await page.getByLabel("Connection label").fill("Demo Google");
  await page.getByRole("button", { name: "Add connection" }).click();
  await expect(page.getByText("Demo Google", { exact: true })).toBeVisible();

  await page.getByLabel("Workflow name").fill("Connected draft");
  await page.getByRole("button", { name: "Create workflow" }).click();
  await page.getByLabel("Node type").selectOption({ label: "Google Sheets / Read range" });
  await page.getByRole("button", { name: "Add node" }).click();
  await page.getByRole("combobox", { name: "Connection", exact: true }).selectOption({ label: "Demo Google · Needs setup" });
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Reconnect this account before running the workflow.")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Connection", exact: true }).locator("option:checked")).toHaveText("Demo Google · Needs setup");
});
