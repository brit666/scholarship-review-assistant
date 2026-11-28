// Click-through of every role against a FRESH dev stack (docker compose down -v, then up): assignments are drawn from all
// reviewers in the tenant, so leftover users from earlier runs would receive assignments this test cannot see.
// Saves a screenshot per step in ./screenshots.
const { test, expect } = require("@playwright/test");

const RUN = Date.now().toString(36);
const PW = "E2e-Test-Passw0rd!";
const ADMIN = { email: process.env.ADMIN_EMAIL || "admin@example.test", password: process.env.ADMIN_PASSWORD || "local-dev-password-123" };
const committee = `committee-${RUN}@e2e.test`;
const reviewers = [0, 1, 2].map((i) => `reviewer${i}-${RUN}@e2e.test`);
const applicants = [0, 1].map((i) => `applicant${i}-${RUN}@e2e.test`);
const SCHOLARSHIP = `E2E Scholarship ${RUN}`;

let n = 0;
async function shot(page, name) {
  n += 1;
  await page.screenshot({ path: `screenshots/${String(n).padStart(2, "0")}-${name}.png`, fullPage: true });
}

async function signIn(browser, email, password) {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  page.on("pageerror", (e) => { if (e.message !== "redirecting") throw e; }); // requireRole stops the page script on purpose
  await page.goto("/index.html");
  await page.getByLabel("Email", { exact: true }).first().fill(email);
  await page.locator("#login-password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL(/(admin|committee|reviewer|applicant)\.html/);
  return page;
}

test.describe.configure({ mode: "serial" });

test("admin creates users through the UI", async ({ browser }) => {
  const page = await signIn(browser, ADMIN.email, ADMIN.password);
  await expect(page.getByRole("heading", { name: "Administration" })).toBeVisible();
  for (const [email, role] of [[committee, "committee"], ...reviewers.map((e) => [e, "reviewer"])]) {
    await page.locator("#u-email").fill(email);
    await page.locator("#u-password").fill(PW);
    await page.locator("#u-role").selectOption(role);
    await page.getByRole("button", { name: "Create user" }).click();
    await expect(page.locator("#status")).toContainText("User created");
    await expect(page.locator("#users")).toContainText(email);
  }
  await shot(page, "admin-users");
});

test("applicants register and apply", async ({ browser }) => {
  for (const [i, email] of applicants.entries()) {
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    await page.goto("/index.html");
    await page.locator("#reg-email").fill(email);
    await page.locator("#reg-password").fill(PW);
    await page.getByRole("button", { name: "Create applicant account" }).click();
    await page.waitForURL(/applicant\.html/);
    if (i === 0) await shot(page, "applicant-empty");
    // the scholarship is created by the committee in the next test; create it lazily here via the committee UI
    await ctx.close();
  }
});

test("committee creates a scholarship", async ({ browser }) => {
  const page = await signIn(browser, committee, PW);
  await page.locator("summary", { hasText: "Set up a new scholarship" }).click();
  await page.locator("#s-name").fill(SCHOLARSHIP);
  await page.locator("#s-budget").fill("20000");
  await page.getByRole("button", { name: "Create scholarship" }).click();
  await expect(page.locator("#status")).toContainText("Scholarship created");
  await expect(page.locator("#scholarship-info")).toContainText("20000");
  await shot(page, "committee-scholarship");
});

test("applicants submit applications (Bangla text included)", async ({ browser }) => {
  for (const [i, email] of applicants.entries()) {
    const page = await signIn(browser, email, PW);
    await page.locator("#scholarship").selectOption({ label: `${SCHOLARSHIP} (PLACEHOLDER-NOT-APPROVED-v1)` });
    await page.locator("#requested").fill("15000");
    await page.locator("#ev-name").fill(`Applicant Name ${i}`);
    await page.locator("#ev-gpa").fill(i === 0 ? "3.9" : "3.6");
    await page.locator("#ev-institution").fill("Synthetic College");
    await page.locator("#ev-statement").fill("আমার পরিবারের আয় সীমিত, তাই এই বৃত্তি আমার জন্য গুরুত্বপূর্ণ।");
    await page.locator("input[name=doc][value=transcript]").check();
    await page.getByRole("button", { name: "Submit application" }).click();
    await expect(page.locator("#status")).toContainText("Application submitted");
    await expect(page.locator("#detail")).toContainText("আমার পরিবারের আয়");
    await shot(page, `applicant-${i}-submitted`);
  }
});

test("committee runs eligibility and assigns reviewers", async ({ browser }) => {
  const page = await signIn(browser, committee, PW);
  await page.locator("#scholarship-select").selectOption({ label: `${SCHOLARSHIP} (PLACEHOLDER-NOT-APPROVED-v1)` });
  await expect(page.locator("#apps tbody tr")).toHaveCount(2);
  for (let i = 0; i < 2; i++) {
    await page.locator("#apps").getByRole("button", { name: "Run eligibility check" }).first().click();
    await expect(page.locator("#status")).toContainText("Eligibility check finished", { timeout: 30000 });
  }
  for (let i = 0; i < 2; i++) {
    await page.locator("#apps").getByRole("button", { name: "Assign reviewers" }).first().click();
    await expect(page.locator("#status")).toContainText("Assigned 2 reviewers");
  }
  await shot(page, "committee-assigned");
});

test("reviewers see masked applications and submit signed scores", async ({ browser }) => {
  let scored = 0;
  for (const [i, email] of reviewers.entries()) {
    const page = await signIn(browser, email, PW);
    await expect(page.getByRole("heading", { name: "Applications assigned to me" })).toBeVisible();
    await expect(page.locator("#list")).not.toBeEmpty(); // wait for the list (table or empty message) to render
    const rows = await page.locator("#list tbody tr").count();
    for (let r = 0; r < rows; r++) {
      await page.locator("#list").getByRole("button", { name: "Open" }).nth(r).click();
      const detail = page.locator("#detail");
      await expect(detail).toContainText("gpa");
      for (const leaked of ["Applicant Name", "e2e.test", "Synthetic College"]) await expect(detail).not.toContainText(leaked);
      if (r === 0 && i === 0) await shot(page, "reviewer-masked-form");
      for (const [k, v] of [["academic", 9 - i], ["need", 8], ["statement", 7]]) {
        await page.getByLabel(new RegExp(`^${k} `)).fill(String(v));
      }
      await page.getByRole("button", { name: "Sign and submit scores" }).click();
      await expect(page.locator("#status")).toContainText("Scores signed and submitted");
      scored += 1;
    }
  }
  expect(scored).toBe(4); // 2 applications x 2 reviewers
});

test("committee compares scores, plans, approves and publishes", async ({ browser }) => {
  const page = await signIn(browser, committee, PW);
  await page.locator("#scholarship-select").selectOption({ label: `${SCHOLARSHIP} (PLACEHOLDER-NOT-APPROVED-v1)` });
  await expect(page.locator("#comparison tbody tr")).toHaveCount(2);
  await shot(page, "committee-comparison");
  await page.getByRole("button", { name: "Snapshot scores and generate award plan" }).click();
  await expect(page.locator("#status")).toContainText("Award plan finished", { timeout: 30000 });
  await expect(page.locator("#plans")).toContainText("proposed");
  await shot(page, "committee-plan");
  await page.getByRole("button", { name: "Approve this plan" }).click();
  await expect(page.locator("#status")).toContainText("Plan approved");
  await page.getByRole("button", { name: "Publish approved awards" }).click();
  await expect(page.locator("#status")).toContainText("Published 1 award");
  const scholarshipId = (await page.locator("#scholarship-info code").textContent()).trim();
  await shot(page, "committee-published");

  const pub = await browser.newPage();
  await pub.goto(`/public.html?s=${scholarshipId}`);
  await expect(pub.locator("#awards")).toContainText("AWD-");
  await expect(pub.locator("#awards")).toContainText(SCHOLARSHIP);
  await expect(pub.locator("body")).not.toContainText("Applicant Name");
  await shot(pub, "public-awards");
});

test("an unfunded applicant sees the reason and can appeal; committee sees the appeal", async ({ browser }) => {
  let appealed = false;
  for (const email of applicants) {
    const page = await signIn(browser, email, PW);
    await page.locator("#mine").getByRole("button", { name: "Open" }).click();
    const detail = page.locator("#detail");
    await expect(detail).toContainText("Decision"); // wait for the detail to render before branching
    if ((await detail.textContent()).includes("Not approved")) {
      await expect(detail).toContainText("Not funded");
      await shot(page, "applicant-rejected");
      await page.locator("#appeal-note").fill("Please re-check my transcript.");
      await page.getByRole("button", { name: "Open appeal" }).click();
      await expect(page.locator("#status")).toContainText("Appeal opened");
      appealed = true;
    } else {
      await expect(detail).toContainText("Approved");
      await shot(page, "applicant-approved");
    }
  }
  expect(appealed).toBe(true);
  const page = await signIn(browser, committee, PW);
  await page.locator("#scholarship-select").selectOption({ label: `${SCHOLARSHIP} (PLACEHOLDER-NOT-APPROVED-v1)` });
  await expect(page.locator("#appeals")).toContainText("Please re-check my transcript.");
  await shot(page, "committee-appeals");
});

test("wrong-role page access never shows another role's screen", async ({ browser }) => {
  const page = await signIn(browser, applicants[0], PW);
  await page.goto("/committee.html");
  // committee.html bounces to the sign-in page, which sends a signed-in applicant on to their own home page
  await expect(page).toHaveURL(/applicant.html/);
  await expect(page.getByRole("heading", { name: "My applications" })).toBeVisible();
});
