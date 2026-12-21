import { expect, test } from "@playwright/test";

test("adds an encrypted static credential and approves a domain", async ({ page }) => {
  const suffix = Date.now();
  await page.goto("/");
  await page.getByRole("button", { name: "Create a workspace" }).click();
  await page.getByLabel("Your name").fill("Integration owner");
  await page.getByLabel("Workspace name").fill(`Integrations ${suffix}`);
  await page.getByLabel("Email", { exact: true }).fill(`integrations-${suffix}@example.com`);
  await page.getByLabel("Password").fill("test-passphrase-only");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();
  await page.locator(".connections-panel > summary").click();
  await page.getByRole("combobox", { name: "Provider" }).selectOption("slack");
  await page.getByLabel("Connection label").fill("Fixture Slack");
  await page.getByLabel("Access token").fill("fixture-test-token-only");
  await page.getByRole("button", { name: "Add connection" }).click();
  await expect(page.getByText("Fixture Slack", { exact: true })).toBeVisible();
  const createForm = page.locator("form").filter({ has: page.getByRole("button", { name: "Add connection" }) });
  await expect(createForm.getByLabel("Access token")).toHaveValue("");

  await page.getByText("Approved HTTP destinations", { exact: true }).click();
  await page.getByLabel("Domain", { exact: true }).fill("api.example.com");
  await page.getByRole("button", { name: "Approve domain" }).click();
  await expect(page.getByText("api.example.com", { exact: true })).toBeVisible();
});
