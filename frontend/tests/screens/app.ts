import { type ChildProcess, spawn } from "node:child_process";
import { createHmac } from "node:crypto";
import { copyFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Locator, type Page } from "@playwright/test";
import { bn } from "../../src/i18n/bn.ts";
import { type Words, en } from "../../src/i18n/en.ts";

export { expect };
type Person = "Nadia" | "Karim" | "Rahima" | "Guest";
type PageName = "today" | "cases" | "books" | "report" | "files" | "accuracy" | "history" | "settings";

/** Milao as a person using it would describe it: enter as someone, open a page, press a button. */
export class App {
  readonly page: Page;
  readonly t: Words;
  readonly lang: "en" | "bn";
  readonly phone: boolean;
  readonly complaints: string[] = [];

  constructor(page: Page, lang: "en" | "bn") {
    this.page = page;
    this.lang = lang;
    this.t = lang === "bn" ? bn : en;
    this.phone = page.viewportSize()!.width < 500;
    page.on("pageerror", (error) => this.complaints.push(error.message));
    page.on("console", (message) => {
      // A refused request is logged by the browser itself, and several tests ask to be refused.
      if (message.type() === "error" && !message.text().includes("the server responded with a status of"))
        this.complaints.push(message.text());
    });
  }

  button(name: string, inside: Page | Locator = this.page): Locator {
    return inside.getByRole("button", { name, exact: true });
  }

  async enterAs(person: Person): Promise<void> {
    await this.page.goto("/");
    await this.button(`${this.t.cover.enterAs(person)} ${this.t.roles[ROLES[person]].about}`).click();
    await expect(this.page.locator(".page h1")).toBeVisible();
  }

  async signInWith(email: string, password: string): Promise<void> {
    await this.page.goto("/");
    await this.button(this.t.cover.withPassword).click();
    await this.page.getByLabel(this.t.cover.email).fill(email);
    await this.page.getByLabel(this.t.cover.password, { exact: true }).fill(password);
    await this.button(this.t.cover.signIn).click();
  }

  async leave(): Promise<void> {
    if (this.phone) await this.button(this.t.pages.more).click();
    await this.page.getByRole("button", { name: this.t.common.switchPerson }).locator("visible=true").click();
    await expect(this.page.locator(".cover")).toBeVisible();
  }

  async open(name: PageName): Promise<void> {
    const inBar = !this.phone || ["today", "cases", "report"].includes(name);
    if (!inBar) await this.button(this.t.pages.more).click();
    const menu = this.page.locator(!this.phone ? ".spine" : inBar ? ".dock" : ".sheet");
    await menu.getByRole("link", { name: this.t.pages[name], exact: true }).click();
    await expect(menu.locator("[aria-current=page]")).toHaveText(this.t.pages[name], { useInnerText: false });
    await expect(this.page.locator(".loading")).toHaveCount(0);
  }

  async openCase(kind: keyof Words["kinds"], status = "open"): Promise<Locator> {
    await this.page.goto(`/cases?kind=${kind}&status=${status}`);
    await this.page.locator(".case-list li a").first().click();
    const article = this.page.locator(".case-detail article");
    await expect(article.locator("h2")).toHaveText(this.t.kinds[kind].name);
    return article;
  }

  /** Nothing wider than the screen, and no accessibility rule broken. */
  async check(): Promise<void> {
    await expect(this.page.locator(".loading, .thinking")).toHaveCount(0);
    // An animation inside something folded away never finishes, so do not wait forever.
    await this.page.evaluate(() =>
      Promise.race([
        Promise.allSettled(document.getAnimations().map((a) => a.finished)),
        new Promise((done) => setTimeout(done, 1200)),
      ]),
    );
    const spill = await this.page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    expect(spill, "wider than the screen").toBeLessThanOrEqual(0);
    const { violations } = await new AxeBuilder({ page: this.page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"])
      .analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`)).toEqual([]);
  }
}

const ROLES = { Nadia: "analyst", Karim: "approver", Rahima: "owner", Guest: "viewer" } as const;

/** One Milao, with its own invented shop, for each worker. */
async function serve(): Promise<{ url: string; stop: () => Promise<void> }> {
  const folder = mkdtempSync(join(tmpdir(), "milao-"));
  const backend = resolve(import.meta.dirname, "../../../backend");
  copyFileSync(process.env.MILAO_READY_SHOP!, join(folder, "milao.db"));
  const server: ChildProcess = spawn(
    process.env.MILAO_PYTHON ?? "python",
    ["-m", "milao", "serve", "--demo", "--port", "0"],
    {
      cwd: folder,
      env: { ...process.env, PYTHONPATH: backend, DATABASE_URL: `sqlite:///${folder.replaceAll("\\", "/")}/milao.db` },
      stdio: ["ignore", "ignore", "pipe"],
    },
  );
  let log = "";
  const url = await new Promise<string>((ready, failed) => {
    server.stderr!.on("data", (chunk) => {
      log += chunk;
      const found = log.match(/is ready at (http\S+)/);
      if (found) ready(found[1]!);
    });
    server.on("error", failed);
    server.on("exit", (code) => failed(new Error(`Milao stopped with ${code}\n${log}`)));
  });
  return {
    url,
    stop: () =>
      new Promise((done) => {
        server.on("exit", () => {
          rmSync(folder, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
          done();
        });
        server.kill();
      }),
  };
}

export const test = base.extend<{ app: App }, { milao: { url: string } }>({
  milao: [
    async ({}, use) => {
      const server = await serve();
      await use(server);
      await server.stop();
    },
    { scope: "worker", timeout: 60_000 },
  ],
  baseURL: async ({ milao }, use) => use(milao.url),
  app: async ({ page }, use, info) => {
    const { lang, theme } = info.project.metadata as { lang: "en" | "bn"; theme: string };
    await page.addInitScript(
      ([l, c]) => {
        if (localStorage.getItem("milao-lang")) return;
        localStorage.setItem("milao-lang", l!);
        localStorage.setItem("milao-theme", c!);
      },
      [lang, theme],
    );
    const app = new App(page, lang);
    await use(app);
    expect(app.complaints, "errors in the browser's console").toEqual([]);
  },
});

/** The six digits an authenticator app would show, `ahead` steps from now. */
export function sixDigits(secret: string, ahead = 0): string {
  const bits = [...secret.replaceAll(/[\s=]/g, "")]
    .map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0"))
    .join("");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((byte) => Number.parseInt(byte, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + ahead));
  const digest = createHmac("sha1", key).update(counter).digest();
  const at = digest.at(-1)! & 15;
  return String((digest.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}
