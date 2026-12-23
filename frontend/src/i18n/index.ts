import { bn } from "./bn.ts";
import { type Words, en } from "./en.ts";

export type Lang = "en" | "bn";
export type Theme = "system" | "light" | "dark";
export const LANGS: Lang[] = ["en", "bn"];
export const WORDS: Record<Lang, Words> = { en, bn };

/** The words in the language now chosen. A live binding: read it while rendering, never store it. */
export let t: Words = en;
export let lang: Lang = "en";

const LANG_KEY = "milao-lang";
const THEME_KEY = "milao-theme";
const listeners = new Set<() => void>();

export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Storage can be blocked, and then a choice simply lasts until the page closes. */
function remember(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // As above.
  }
}

function recall(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function use(next: Lang): void {
  lang = next;
  t = WORDS[next];
  document.documentElement.lang = next;
}

export function setLang(next: Lang): void {
  use(next);
  remember(LANG_KEY, next);
  for (const listener of listeners) listener();
}

export let theme: Theme = "system";

export function setTheme(next: Theme): void {
  theme = next;
  remember(THEME_KEY, next);
  showTheme();
  for (const listener of listeners) listener();
}

function showTheme(): void {
  document.documentElement.dataset.theme = theme;
}

export function start(): void {
  const saved = recall(LANG_KEY);
  use(saved === "bn" || saved === "en" ? saved : navigator.language.startsWith("bn") ? "bn" : "en");
  const shade = recall(THEME_KEY);
  theme = shade === "light" || shade === "dark" ? shade : "system";
  showTheme();
}
