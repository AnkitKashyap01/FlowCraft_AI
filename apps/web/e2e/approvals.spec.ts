import { expect, test } from "@playwright/test";

test("runs a JavaScript transform and resumes from the approval inbox", async ({ page }) => {
  const suffix = Date.now();
  const workspace = `Review ${suffix}`;
  const apiBase = process.env.PLAYWRIGHT_API_URL ?? "http://localhost:8000";
  await page.goto("/");
  await page.getByRole("button", { name: "Create a workspace" }).click();
  await page.getByLabel("Your name").fill("Review owner");
  await page.getByLabel("Workspace name").fill(workspace);
  await page.getByLabel("Email", { exact: true }).fill(`review-${suffix}@example.com`);
  await page.getByLabel("Password").fill("test-passphrase-only");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();
  await expect(page.getByRole("heading", { name: workspace, exact: true })).toBeVisible();

  const session = await (await page.request.get(apiBase + "/api/v1/auth/session")).json();
  const [workspaceRecord] = await (await page.request.get(apiBase + "/api/v1/workspaces")).json();
  const workflow = await page.request.post(apiBase + "/api/v1/workspaces/" + workspaceRecord.id + "/workflows", {
    headers: { "X-CSRF-Token": session.csrf_token },
    data: {
      name: "Transform and approve",
      graph: {
        nodes: [
          { id: "start", type: "manual_trigger", version: 1, config: {} },
          { id: "sum", type: "code", version: 1, config: {
            source: "input => input.rows.reduce((total, value) => total + value, 0)",
            input: { rows: [3, 4, 5] },
          } },
          { id: "review", type: "approval", version: 1, config: {
            title: "Review the computed total", reviewer_user_ids: [session.user_id],
            review: { total: { $ref: "sum.result" } },
          } },
        ],
        edges: [
          { from: "start", port: "main", to: "sum" },
          { from: "sum", port: "main", to: "review" },
        ],
      },
    },
  });
  expect(workflow.ok()).toBeTruthy();
  await page.reload();
  await page.getByRole("button", { name: "Transform and approve", exact: true }).click();
  await page.getByRole("button", { name: "Show run activity" }).click();
  await page.getByRole("button", { name: "Test saved draft" }).click();
  await page.getByRole("button", { name: "Approvals", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Review the computed total" })).toBeVisible({ timeout: 15_000 });
  await expect(page.locator(".approval-request pre")).toContainText('"total": 12');
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Review approved.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Workflows", exact: true }).click();
  await page.getByRole("button", { name: "Transform and approve", exact: true }).click();
  await page.getByRole("navigation", { name: "Workflow views" }).getByRole("button", { name: "Executions" }).click();
  await page.getByRole("button", { name: /Draft run .* Revision 1/ }).click();
  await expect(page.getByText("Run status Succeeded", { exact: true })).toBeVisible({ timeout: 15_000 });
});
