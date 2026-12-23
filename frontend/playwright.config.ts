import { defineConfig } from "@playwright/test";

/** Every test runs twice, so both languages, both themes, and phone and desktop are all pressed. */
export default defineConfig({
  testDir: "tests/screens",
  globalSetup: "./tests/screens/shop.ts",
  fullyParallel: true,
  workers: process.env.CI ? 2 : 4,
  timeout: 90_000,
  expect: { timeout: 20_000 },
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    // On a computer with Chrome already installed, set MILAO_CHROME=chrome and nothing is downloaded.
    channel: process.env.MILAO_CHROME,
    trace: "retain-on-failure",
    actionTimeout: 20_000,
    permissions: ["clipboard-read", "clipboard-write"],
  },
  projects: [
    { name: "desktop-en-light", use: { viewport: { width: 1366, height: 850 } }, metadata: { lang: "en", theme: "light" } },
    {
      name: "phone-bn-dark",
      use: { viewport: { width: 390, height: 844 }, hasTouch: true },
      metadata: { lang: "bn", theme: "dark" },
    },
  ],
});
