import { App, expect, sixDigits, test } from "./app.ts";

const KINDS = [
  "paid_not_recorded",
  "claimed_no_payment",
  "trx_reused",
  "duplicate_charge",
  "amount_mismatch",
  "not_settled",
  "payout_mismatch",
  "refund_missing",
  "orphan_payment",
] as const;

test("a case of every kind can be decided, and gets its stamp", async ({ app }) => {
  await app.enterAs("Nadia");
  for (const kind of KINDS) {
    const article = await app.openCase(kind);
    if (kind === "paid_not_recorded" || kind === "payout_mismatch") await app.check();
    const primary = article.locator(".decision button.primary");
    if (await primary.count()) {
      await primary.click();
      await expect(article.locator(".stamp").or(article.getByText(app.t.one.approverNeeded))).toBeVisible();
    }
  }
});

test("an unsure match: read the reasons, choose, confirm", async ({ app }) => {
  const { t } = app;
  await app.enterAs("Nadia");
  const article = await app.openCase("needs_review");
  const confirm = article.locator(".decision button.primary");
  await expect(confirm).toBeDisabled();
  const why = article.locator(".why").first();
  await why.locator("summary").click();
  await expect(why.locator("li")).toHaveCount(5);
  await app.check();
  await article.getByRole("radio").first().check();
  const chosen = await article.locator(".candidate strong").first().textContent();
  await confirm.click();
  await expect(article.locator(".stamp")).toHaveText(t.statuses.resolved);
  await expect(article.locator(".decision.closed h3")).toContainText(chosen!);
  await app.check();
});

test("dismissing needs a reason", async ({ app }) => {
  const { t } = app;
  await app.enterAs("Nadia");
  const article = await app.openCase("orphan_payment");
  await app.button(t.actions.dismiss.button, article).click();
  await expect(app.button(t.actions.dismiss.button, article)).toBeDisabled();
  await app.button(t.cover.back, article).click();
  await app.button(t.actions.dismiss.button, article).click();
  await article.getByRole("textbox").fill("The owner's own transfer");
  await app.button(t.actions.dismiss.button, article).click();
  await expect(article.locator(".decision.closed")).toContainText("The owner's own transfer");
});

test("phone numbers are hidden until someone asks, and asking is written down", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Nadia");
  const article = await app.openCase("claimed_no_payment");
  await expect(article).toContainText("•••••");
  await app.button(t.one.showPhone, article).click();
  await expect(article).not.toContainText("•••••");
  await app.open("history");
  await expect(page.locator(".history strong").first()).toHaveText(t.happened.phone_seen);
});

test("a message for the customer, in either language, ready to paste", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Nadia");
  const article = await app.openCase("claimed_no_payment");
  await article.locator(".message summary").click();
  const letter = article.locator(".letter");
  await app.button("English", article).click();
  await expect(letter).toHaveAttribute("lang", "en");
  await app.button("বাংলা", article).click();
  await expect(letter).toHaveText(/[\u0980-\u09ff]/);
  await app.button(t.common.copy, article).click();
  await expect(app.button(t.common.copied, article)).toBeVisible();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied.replaceAll("\r\n", "\n")).toBe(await letter.textContent());
  if (app.phone) await article.locator(".back").click();
});

test("a large amount takes two people", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Karim");
  await app.open("today");
  await page.locator("a[href*=pending]").click();
  await page.locator(".case-list li a").first().click();
  const article = page.locator(".case-detail article");
  await app.check();
  await app.button(t.one.sendBack, article).click();
  await expect(article.locator(".decision button.primary")).toBeVisible();
  const address = page.url().split("?")[0]!;
  await app.leave();

  await app.enterAs("Nadia");
  await page.goto(address);
  await article.locator(".decision button.primary").click();
  await expect(article.getByText(t.one.approverNeeded)).toBeVisible();
  await app.leave();

  await app.enterAs("Karim");
  await page.goto(address);
  await app.button(t.one.approve, article).click();
  await expect(article.locator(".stamp")).toBeVisible();
});

test("settings: language, colours and password", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Guest");
  await app.open("settings");
  const main = page.locator("main");
  await app.button(t.settings.themes.light, main).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await app.button(t.settings.themes.dark, main).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await app.button(app.lang === "en" ? "বাংলা" : "English", main).click();
  await expect(page.locator("html")).not.toHaveAttribute("lang", app.lang);
  await app.button(app.lang === "en" ? "English" : "বাংলা", main).click();

  const change = async (old: string, next: string) => {
    await main.getByLabel(t.settings.oldPassword).fill(old);
    await main.locator("input[name=new]").fill(next);
    await app.button(t.settings.changePassword, main).click();
  };
  await change("not the password", "a brand new sentence");
  await expect(main.getByRole("alert")).toBeVisible();
  await change("milao-demo", "a brand new sentence");
  await expect(main.getByText(t.settings.passwordChanged)).toBeVisible();
  await app.leave();
  await app.signInWith("guest@demo.milao", "a brand new sentence");
  await expect(page.locator(".page h1")).toContainText("৳");
});

test("two-step sign-in, from the QR code to signing in with it", async ({ app, page }) => {
  const { t } = app;
  await app.enterAs("Karim");
  await app.open("settings");
  const main = page.locator("main");
  await app.button(t.settings.turnOn, main).click();
  await expect(page.locator(".qr path")).toHaveAttribute("d", /^M/);
  await app.button(t.common.cancel, main).click();
  await app.button(t.settings.turnOn, main).click();
  const secret = (await main.locator("code").textContent())!;
  await main.getByLabel(t.cover.code, { exact: true }).fill("000000");
  await app.button(t.settings.confirm, main).click();
  await expect(main.getByRole("alert")).toBeVisible();
  await app.check();
  await main.getByLabel(t.cover.code, { exact: true }).fill(sixDigits(secret));
  await app.button(t.settings.confirm, main).click();
  await expect(main.locator(".codes li").first()).toBeVisible();
  const codes = await main.locator(".codes li").allTextContents();
  expect(codes.length).toBeGreaterThan(5);
  await app.button(t.settings.saved, main).click();
  await app.leave();

  const enter = async (code: string) => {
    await app.button(`${t.cover.enterAs("Karim")} ${t.roles.approver.about}`).click();
    await page.getByLabel(t.cover.code).fill(code);
    await app.button(t.cover.signIn).click();
  };
  await enter("123456");
  await expect(page.getByRole("alert")).toBeVisible();
  await app.check();
  await app.button(t.cover.back).click();
  await enter(codes[0]!);
  await expect(page.locator(".page h1")).toBeVisible();
  await app.open("settings");
  await expect(main.getByText(t.settings.twoStepOn(codes.length - 1, "|").split("|")[0]!)).toBeVisible();
  await app.button(t.settings.turnOff, main).click();
  await main.getByLabel(t.settings.confirmPassword).fill("milao-demo");
  await app.button(t.settings.turnOff, main).click();
  await expect(app.button(t.settings.turnOn, main)).toBeVisible();
});

test("signing another device out", async ({ app, page, browser, milao }) => {
  const { t } = app;
  const other = await browser.newPage({ baseURL: milao.url, viewport: page.viewportSize()! });
  const elsewhere = new App(other, "en");
  await elsewhere.enterAs("Nadia");
  await app.enterAs("Nadia");
  await app.open("settings");
  const signOut = app.button(t.settings.signOutDevice, page.locator(".rows").first());
  await expect(signOut.first()).toBeVisible(); // the list has loaded, and the other device is on it
  while (await signOut.count()) {
    const left = await signOut.count();
    await signOut.first().click();
    await expect(signOut).toHaveCount(left - 1);
  }
  await expect(page.getByText(t.settings.here, { exact: true })).toBeVisible();
  await other.getByRole("link", { name: elsewhere.t.pages.books }).locator("visible=true").or(other.getByRole("link", { name: elsewhere.t.pages.cases }).locator("visible=true")).first().click();
  await expect(other.locator(".cover")).toBeVisible();
  await other.close();
});

test("people: add, sign in for the first time, change role, reset, stop and restore", async ({ app, page }, info) => {
  const { t } = app;
  const email = `rina${info.workerIndex}@shop.test`;
  const main = page.locator("main");
  await app.enterAs("Rahima");
  await app.open("settings");
  await app.button(t.settings.addPerson, main).click();
  await app.button(t.common.cancel, main).click();
  await app.button(t.settings.addPerson, main).click();
  await main.getByLabel(t.settings.name, { exact: true }).fill("Rina");
  await main.getByLabel(t.cover.email).fill(email);
  await main.locator("select[name=role]").selectOption("viewer");
  await app.button(t.settings.addPerson, main).click();
  const note = main.locator(".note");
  const password = (await note.locator("code").textContent())!;
  await app.check();
  await app.button(t.common.copy, note).click();
  await app.button(t.common.close, note).click();
  await expect(note).toHaveCount(0);
  await app.leave();

  await app.signInWith(email, password);
  await expect(page.getByRole("heading", { name: t.settings.ownPassword })).toBeVisible();
  await app.check();
  await page.getByLabel(t.settings.oldPassword).fill(password);
  await page.locator("input[name=new]").fill("rina keeps the shop tidy");
  await app.button(t.settings.changePassword).click();
  await expect(page.locator(".page h1")).toContainText("৳");
  await app.leave();

  await app.enterAs("Rahima");
  await app.open("settings");
  const row = main.locator(".rows li").filter({ hasText: email });
  await row.getByRole("combobox").selectOption("approver");
  await expect(row.getByRole("combobox")).toHaveValue("approver");
  await app.button(t.settings.reset, row).click();
  await expect(note.locator("code")).not.toHaveText(password);
  await app.button(t.settings.stop, row).click();
  await expect(row).toContainText(t.settings.stopped);
  await app.button(t.settings.restore, row).click();
  await expect(app.button(t.settings.stop, row)).toBeVisible();
});

test("a customer's number can be found, and erased for good", async ({ app, page }) => {
  const { t } = app;
  const main = page.locator("main");
  await app.enterAs("Rahima");
  const article = await app.openCase("claimed_no_payment");
  await app.button(t.one.showPhone, article).click();
  await expect(article).not.toContainText("•••••");
  const shown = (await article.textContent())!.replaceAll(/[০-৯]/g, (d) => String(d.charCodeAt(0) - 0x9e6));
  const phone = shown.match(/01\d{9}/)![0];

  await app.open("settings");
  const box = main.getByLabel(t.settings.phone);
  await box.fill("01099999999");
  await app.button(t.settings.find, main).click();
  await expect(main.getByText(t.settings.nothingHeld)).toBeVisible();
  await box.fill(phone);
  await app.button(t.settings.find, main).click();
  await expect(main.locator(".held li").first()).toBeVisible();
  await app.button(t.settings.erase, main).click();
  await app.button(t.common.cancel, main).click();
  await app.button(t.settings.erase, main).click();
  await app.check();
  await app.button(t.settings.eraseYes, main).click();
  await expect(main.locator(".good")).toBeVisible();
  await box.fill(phone);
  await app.button(t.settings.find, main).click();
  await expect(main.getByText(t.settings.nothingHeld)).toBeVisible();
});
