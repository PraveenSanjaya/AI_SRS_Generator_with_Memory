import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

const NOTES = `Priya: Customers need to be able to see which tables are free for a given date and time.
Priya: The system must prevent double bookings of the same table at the same time.
Tom: Customers can cancel a reservation but there should be a cancellation deadline, we have not decided it yet.
Priya: The booking search should be fast, people hate waiting.
Tom: Administrators must be able to add and remove reservations for walk-ins.`;

async function signIn(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Projects", exact: true })).toBeVisible();
}

test("full workflow: project -> notes -> clarify -> approve -> SRS -> export -> reload -> isolation -> issues", async ({ page, browser, request }) => {
  const email = `e2e-${Date.now()}@example.com`;
  await signIn(page, email);

  // 1. create a project
  await page.getByRole("button", { name: "New project" }).click();
  await page.getByLabel("Project name").fill("E2E Reservations");
  await page.getByLabel("Goals").fill("Let customers book tables online");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page.getByRole("heading", { name: "E2E Reservations" })).toBeVisible();
  const projectUrl = page.url();
  const projectId = projectUrl.split("/projects/")[1].split("/")[0];
  await expect(page.getByRole("note")).toContainText("MOCK AI MODE");

  // 2-3. add a transcript and process it into candidate requirements
  await page.getByRole("link", { name: "Sources", exact: true }).click();
  await page.getByLabel("Source title").fill("Kickoff notes");
  await page.getByLabel("Text", { exact: true }).fill(NOTES);
  await page.getByRole("button", { name: "Add and process" }).click();
  await expect(page.getByText("Processing finished.")).toBeVisible();
  await page.getByRole("link", { name: "Requirements", exact: true }).click();
  await expect(page.getByTestId("req-FR-001")).toBeVisible();
  await expect(page.getByText("double bookings").first()).toBeVisible();
  await expect(page.getByText(/Kickoff notes · line/).first()).toBeVisible(); // evidence is shown

  // 4. answer a clarification
  await page.getByRole("link", { name: "Clarifications", exact: true }).click();
  const q = page.getByTestId("question").filter({ hasText: "time limit" }).first();
  await expect(q).toContainText("Why it matters");
  await q.getByLabel("Your answer").fill("Customers can cancel up to 2 hours before the reservation time.");
  await q.getByRole("button", { name: "Save answer" }).click();
  await expect(page.getByText(/Recorded decision DEC-001/)).toBeVisible();

  // 5. approve a requirement
  await page.getByRole("link", { name: "Requirements", exact: true }).click();
  const card = page.getByRole("listitem").filter({ hasText: "prevent double bookings" }).first();
  await card.getByRole("button", { name: "Approve" }).click();
  await expect(card.getByText("approved", { exact: true })).toBeVisible();

  // 6-7. generate SRS, edit a section, save a new version, compare
  await page.getByRole("link", { name: "SRS versions", exact: true }).click();
  await page.getByRole("button", { name: "Generate SRS draft" }).click();
  await expect(page.getByText("Draft generated.")).toBeVisible();
  await expect(page.getByText("generated with MOCK AI")).toBeVisible();
  await page.getByLabel("3. Product Scope").fill("Hand-edited scope: online reservations only.");
  await page.getByLabel("Change note").fill("Narrow the scope");
  await page.getByRole("button", { name: /Save as new version/ }).click();
  await expect(page.getByLabel("Version", { exact: true })).toContainText("v2");
  await page.getByRole("button", { name: "Compare" }).click();
  await expect(page.getByRole("region", { name: "Version comparison" })).toContainText("Hand-edited scope");

  // 8. export DOCX and PDF
  for (const [label, ext] of [["Export DOCX", "docx"], ["Export PDF", "pdf"]] as const) {
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: label }).click()]);
    expect(dl.suggestedFilename()).toMatch(new RegExp(`\\.${ext}$`));
    const path = await dl.path();
    const head = readFileSync(path!).subarray(0, 4).toString("latin1");
    expect(head).toBe(ext === "pdf" ? "%PDF" : "PK\u0003\u0004");
  }

  // 9. reload: memory persists
  await page.goto(`/projects/${projectId}/memory`);
  await page.reload();
  await expect(page.getByTestId("decision-DEC-001")).toContainText("2 hours");

  // 10. another user cannot retrieve the project's data
  const other = await browser.newContext();
  const p2 = await other.newPage();
  await signIn(p2, `intruder-${Date.now()}@example.com`);
  await p2.goto(`/projects/${projectId}/requirements`);
  await expect(p2.getByRole("alert")).toContainText("not found, or you do not have access");
  const tok = await p2.evaluate(() => localStorage.getItem("srs_token"));
  const apiRes = await request.get(`http://localhost:8000/api/projects/${projectId}/requirements`, { headers: { Authorization: `Bearer ${tok}` } });
  expect(apiRes.status()).toBe(404);
  await other.close();

  // 11. issue preview and confirmed creation with the mock integration
  await page.getByRole("link", { name: "Integrations", exact: true }).click();
  await expect(page.getByText(/Mock integration/)).toBeVisible();
  await page.getByLabel("Repository (owner/name)").fill("acme/reservations");
  await page.getByRole("button", { name: "Validate and save" }).click();
  await expect(page.getByText("Connected repository:")).toBeVisible();
  await page.getByRole("checkbox").first().check();
  await page.getByRole("button", { name: "Preview issues" }).click();
  await expect(page.getByText("Preview only")).toBeVisible();
  await expect(page.getByTestId("issue-draft").first()).toContainText("[FR-");
  const create = page.getByRole("button", { name: "Create issues" });
  await expect(create).toBeDisabled(); // explicit confirmation required
  await page.getByRole("checkbox", { name: /I confirm/ }).check();
  await create.click();
  await expect(page.getByRole("status").filter({ hasText: "Result:" })).toContainText("created");
});

test("unauthenticated users are redirected to sign in, and expired sessions explain themselves", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await page.evaluate(() => localStorage.setItem("srs_token", "not-a-valid-token"));
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByRole("status")).toContainText(/sign in/i);
});
