import { expect, test } from "@playwright/test";

test("generates a draft that needs resources and previews a schedule revision", async ({ page }) => {
  test.skip(process.env.PLAYWRIGHT_AI_FIXTURE !== "1", "Run against the deterministic AI fixture");
  const suffix = Date.now();
  await page.goto("/");
  await page.getByRole("button", { name: "Create a workspace" }).click();
  await page.getByLabel("Your name").fill("Prompt owner");
  await page.getByLabel("Workspace name").fill(`Prompt workspace ${suffix}`);
  await page.getByLabel("Email", { exact: true }).fill(`prompt-${suffix}@example.com`);
  await page.getByLabel("Password").fill("test-passphrase-only");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();
  await page.getByText("Generate from a prompt", { exact: true }).click();
  await page.getByLabel("Describe the workflow").fill("Read the Sales spreadsheet every weekday at 9 a.m. IST");
  await page.getByRole("button", { name: "Preview draft" }).click();
  await expect(page.getByText("Which spreadsheet should this workflow read?", { exact: true })).toBeVisible();
  await expect(page.locator(".workflow-canvas .node-proposed")).toHaveCount(2);
  await page.getByRole("button", { name: "Apply draft", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Workflow proposal", exact: true })).toBeVisible();

  await page.getByLabel("Describe the change").fill("Run this on Mondays only.");
  await page.getByRole("button", { name: "Preview revision" }).click();
  await expect(page.locator(".revision-preview pre")).toContainText('"cron": "0 9 * * 1"');
  await expect(page.getByText("Draft revision 2", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Apply revision" }).click();
  await expect(page.getByText("Revision applied to the draft.", { exact: true })).toBeVisible();
  await expect(page.getByText("Draft revision 3", { exact: true })).toBeVisible();
});
