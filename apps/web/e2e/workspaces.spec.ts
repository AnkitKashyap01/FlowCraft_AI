import { expect, test } from "@playwright/test";

test("creates an owner workspace and preserves the session across reloads", async ({ page }) => {
  const suffix = Date.now();
  const email = `owner-${suffix}@example.com`;
  const workspace = `Workspace ${suffix}`;
  await page.goto("/");
  await page.getByRole("button", { name: "Create a workspace" }).click();
  await page.getByLabel("Your name").fill("Workspace owner");
  await page.getByLabel("Workspace name").fill(workspace);
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password").fill("test-passphrase-only");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();

  await expect(page.getByRole("heading", { name: workspace, exact: true })).toBeVisible();
  await expect(page.getByText(email, { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: workspace, exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});
