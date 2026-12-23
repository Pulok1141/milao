import { readFileSync } from "node:fs";
import { App, expect, test } from "./app.ts";

const PAGES = ["today", "cases", "books", "report", "files", "accuracy", "history", "settings"] as const;

test("the cover: both languages, every colour choice, and all four people", async ({ app, page }) => {
  const { t } = app;
  await page.goto("/");
  await expect(page.locator(".credit")).toContainText("Mahmudul Hasan Pulok");
  await app.check();

  await app.button("English").click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await app.button("বাংলা").click();
  await expect(page.locator("html")).toHaveAttribute("lang", "bn");
  await app.button(app.lang === "en" ? "English" : "বাংলা").click();
  for (const name of ["light", "dark", "system"] as const) {
    await app.button(t.settings.themes[name]).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", name);
  }
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "system");
  await expect(page.locator("html")).toHaveAttribute("lang", app.lang);

  for (const person of ["Nadia", "Karim", "Rahima", "Guest"] as const) {
    await app.enterAs(person);
    await expect(page.locator(".page h1")).toContainText("৳");
    await app.leave();
  }
  await app.button(t.cover.withPassword).click();
  await app.check();
  await app.button(t.cover.back).click();
  await expect(page.locator(".people")).toBeVisible();
});

test("a wrong password is refused", async ({ app, page }) => {
  await app.signInWith("rahima@demo.milao", "not the password");
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.locator(".cover")).toBeVisible();
});

test("every page opens from the menu, fits the screen and is accessible", async ({ app, page }) => {
  await app.enterAs("Rahima");
  for (const name of PAGES) {
    await app.open(name);
    await app.check();
  }
  await page.goBack();
  await expect(page.locator(".page h1")).toHaveText(app.t.pages.history);
  if (app.phone) {
    await app.button(app.t.pages.more).click();
    await app.check();
    await page.locator(".sheet").getByRole("button", { name: app.t.common.close }).click();
    await expect(page.locator(".sheet")).toBeHidden();
  } else {
    await page.reload();
    await expect(page.locator(".page h1")).toBeVisible();
    await page.keyboard.press("Tab");
    await expect(page.locator(".skip")).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.locator("main")).toBeFocused();
  }
});

test("a viewer can look but not change", async ({ app, page }) => {
  await app.enterAs("Guest");
  await expect(app.button(app.t.today.reconcile)).toHaveCount(0);
  const article = await app.openCase("claimed_no_payment");
  await expect(article.locator(".decision")).toHaveCount(0);
  await expect(article.locator(".reveal")).toHaveCount(0);
  await app.open("files");
  await expect(page.getByText(app.t.files.lookOnly)).toBeVisible();
  await expect(page.locator("input[type=file]")).toHaveCount(0);
  await app.open("settings");
  await expect(page.getByRole("heading", { name: app.t.settings.people })).toHaveCount(0);
});

test("today: reconcile, both charts and their tables, and the links", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Nadia");
  await app.button(t.today.reconcile).click();
  await expect(page.locator(".lead")).toContainText(t.today.unchanged("|").split("|")[1]!);

  const charts = page.locator(".figure");
  for (const i of [0, 1]) {
    const chart = charts.nth(i);
    const plot = chart.locator(".plot svg");
    await plot.scrollIntoViewIfNeeded();
    await plot.hover({ position: { x: 120, y: 120 } });
    await expect(chart.locator(".tip")).toBeVisible();
    await page.mouse.move(0, 0);
    await expect(chart.locator(".tip")).toHaveCount(0);
    await plot.focus();
    await page.keyboard.press("ArrowRight");
    await expect(chart.locator(".tip")).toBeVisible();
    await app.button(t.common.table, chart).click();
    await expect(chart.locator("table")).toBeVisible();
    await app.button(t.common.chart, chart).click();
    await expect(chart.locator(".plot")).toBeVisible();
  }

  // The amount said to be late is the amount in the list it leads to.
  const late = charts.nth(1).locator("a[href*=not_settled]");
  const amount = (await late.textContent())!.match(/৳[\d,.০-৯]+/)![0].replace(/[.।]$/, "");
  await late.click();
  await expect(page.locator(".case-list > p")).toContainText(amount);

  await app.open("today");
  await page.locator(".problems a").first().click();
  await expect(page).toHaveURL(/kind=needs_review/);
});

test("cases: tabs, filters, search, pages and the download", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Nadia");
  await app.open("cases");
  const rows = page.locator(".case-list li a");
  await expect(rows.first()).toBeVisible();
  const first = await rows.first().textContent();
  await page.getByRole("link", { name: t.cases.next }).click();
  await expect(page).toHaveURL(/page=2/);
  await expect(rows.first()).not.toHaveText(first!);
  await page.getByRole("link", { name: t.cases.previous }).click();
  await expect(rows.first()).toHaveText(first!);

  for (const tab of ["pending", "closed", "open"] as const) {
    await page.getByRole("link", { name: t.cases.tabs[tab], exact: true }).click();
    await expect(page.locator(".tabs [aria-current=true]")).toHaveText(t.cases.tabs[tab]);
    await expect(rows.first()).toBeVisible();
  }
  await page.getByLabel(t.common.problem).selectOption("not_settled");
  await expect(rows.first()).toContainText(t.kinds.not_settled.name);
  await page.getByLabel(t.common.provider).selectOption("shapla");
  await expect(page).toHaveURL(/provider=shapla/);
  await page.getByLabel(t.common.provider).selectOption("");
  await page.getByLabel(t.common.problem).selectOption("claimed_no_payment");
  await expect(rows.first()).toContainText(t.kinds.claimed_no_payment.name);
  const order = (await rows.first().textContent())!.match(/ORD-\d{5}/)![0];
  await page.getByLabel(t.cases.search).fill(order);
  await expect(rows).toHaveCount(1);
  await page.getByLabel(t.cases.search).fill("nothing like this");
  await expect(page.getByText(t.cases.noMatch)).toBeVisible();
  await page.getByLabel(t.cases.search).fill("");
  await expect(rows.nth(1)).toBeVisible();

  const [file] = await Promise.all([page.waitForEvent("download"), app.button(t.cases.download).click()]);
  expect(file.suggestedFilename()).toBe("milao-cases.csv");
  const text = readFileSync(await file.path(), "utf8");
  expect(text).toContain(order);
  expect(text).not.toMatch(/\b01\d{9}\b/); // whole phone numbers stay inside Milao
});

test("the books balance and pass their check", async ({ app, page }) => {
  await app.enterAs("Karim");
  await app.open("books");
  const totals = page.locator(".ledger tfoot td");
  expect(await totals.nth(0).textContent()).toBe(await totals.nth(1).textContent());
  await app.button(app.t.books.check).click();
  await expect(page.locator(".good")).toBeVisible();
});

test("the report: another month, Excel, and paper", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Karim");
  await app.open("report");
  await expect(page.locator(".sheet-paper")).toBeVisible();
  const month = page.getByLabel(t.report.month);
  await month.selectOption({ index: 6 });
  await expect(page.getByText(t.report.noProblems)).toBeVisible();
  await month.selectOption({ index: 0 });
  await expect(page.getByText(t.report.noProblems)).toHaveCount(0);

  const [file] = await Promise.all([page.waitForEvent("download"), app.button(t.report.excel).click()]);
  expect(file.suggestedFilename()).toMatch(/^milao-\d{4}-\d{2}\.xlsx$/);
  expect(readFileSync(await file.path()).subarray(0, 2).toString()).toBe("PK");

  await page.evaluate(() => {
    window.print = () => document.body.setAttribute("data-printed", "");
  });
  await app.button(t.report.print).click();
  await expect(page.locator("body[data-printed]")).toHaveCount(1);
  await page.emulateMedia({ media: "print" });
  await expect(page.locator(app.phone ? ".dock" : ".spine")).toBeHidden();
  await expect(page.locator(".sheet-paper")).toBeVisible();
});

test("files: every sample goes in, twice changes nothing, and a bad one is refused", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Nadia");
  await app.open("files");
  const kinds = page.locator(".files > li");
  for (const i of [0, 1, 2, 3]) {
    const row = kinds.nth(i);
    const [file] = await Promise.all([page.waitForEvent("download"), app.button(t.files.sample, row).click()]);
    const csv = { name: file.suggestedFilename(), mimeType: "text/csv", buffer: readFileSync(await file.path()) };
    await row.locator("input[type=file]").setInputFiles(csv);
    await expect(row.locator(".good")).toBeVisible();
    await row.locator("input[type=file]").setInputFiles(csv);
    await expect(row.locator(".good")).toContainText(app.lang === "bn" ? /^০/ : /^0 /);
    await row.locator("input[type=file]").setInputFiles({ ...csv, buffer: Buffer.from("what,is\nthis,file\n") });
    await expect(row.getByRole("alert")).toBeVisible();
  }
  await app.check();
  await app.button(t.files.again).click();
  await expect(page.locator(".cover, .page").first()).toBeVisible();
});

test("accuracy: three kinds of shop, the curve and its table", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Guest");
  await app.open("accuracy");
  for (const shop of ["normal", "messy", "live_sale"] as const) {
    await app.button(t.accuracy.shops[shop].name).click();
    await expect(page.getByText(t.accuracy.shops[shop].about)).toBeVisible();
    await expect(page.locator(".plot .trace")).toBeVisible();
  }
  const plot = page.locator(".plot svg");
  await plot.scrollIntoViewIfNeeded();
  await plot.hover({ position: { x: 200, y: 100 } });
  await expect(page.locator(".tip")).toBeVisible();
  await plot.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(page.locator(".tip")).toBeVisible();
  await app.button(t.common.table).click();
  await expect(page.locator(".figure table")).toBeVisible();
});

test("history: filter, a case from it, and its check", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Karim");
  await app.open("history");
  await app.button(t.books.check).click();
  await expect(page.locator(".good")).toBeVisible();
  await page.getByLabel(t.history.filter).selectOption("approved");
  await expect(page.locator(".history strong").first()).toHaveText(t.happened.approved);
  await page.locator(".history a").first().click();
  await expect(page.locator(".case-detail article")).toBeVisible();
});

test("ask: the suggestions, typing in three ways, and following an answer", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Rahima");
  const opener = app.button(app.phone ? t.ask.tab : t.ask.button);
  const panel = page.locator(".ask");
  const answers = panel.locator(".answer");
  for (const question of t.ask.try) {
    await opener.click();
    await app.button(question, panel).click();
    await expect(answers).toHaveCount(1);
    await expect(answers.locator(".by")).toHaveText(t.ask.byMilao);
    await app.button(t.common.close, panel).click();
    await expect(panel).toHaveCount(0);
  }
  await opener.click();
  await app.check();
  let asked = 0;
  for (const question of ["who owes me money", "koto taka milche na?", "আমার টাকা কবে আসবে?"]) {
    await panel.getByRole("textbox").fill(question);
    if (asked) await panel.getByRole("textbox").press("Enter");
    else await app.button(t.ask.send, panel).click();
    asked += 1;
    await expect(answers).toHaveCount(asked);
    await expect(answers.last()).toContainText("৳");
  }
  await app.check();
  await panel.getByRole("textbox").fill("ORD-10001");
  await panel.getByRole("textbox").press("Enter");
  await expect(answers).toHaveCount(asked + 1);
  await panel.getByRole("textbox").fill(t.ask.try[0]!);
  await panel.getByRole("textbox").press("Enter");
  await expect(answers).toHaveCount(asked + 2);
  await answers.last().getByRole("link").first().click();
  await expect(page).toHaveURL(/cases/);
  if (!app.phone) await panel.getByRole("textbox").press("Escape");
  await expect(panel).toHaveCount(0);
});

test("things move, unless the person asked for less movement", async ({ app, page, browser, milao }, info) => {
  await page.goto("/");
  const moving = (p: typeof page) => p.evaluate(() => document.getAnimations().length);
  expect(await moving(page)).toBeGreaterThan(0);
  const calm = await browser.newPage({ reducedMotion: "reduce", baseURL: milao.url, viewport: info.project.use.viewport });
  const still = new App(calm, app.lang);
  await calm.goto("/");
  await expect(calm.locator(".cover")).toBeVisible();
  expect(await moving(calm)).toBe(0);
  expect(still.complaints).toEqual([]);
  await calm.close();
});
