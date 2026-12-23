import assert from "node:assert/strict";
import { test } from "node:test";
import { bn } from "../src/i18n/bn.ts";
import { en } from "../src/i18n/en.ts";

/** Every piece of text, with functions called on sample values. */
function flatten(value: unknown, path = ""): [string, string][] {
  if (typeof value === "string") return [[path, value]];
  if (typeof value === "function") {
    const samples = Array.from({ length: value.length }, () => "2");
    return [[path, String(value(...samples))]];
  }
  return Object.entries(value as object).flatMap(([key, inner]) => flatten(inner, path ? `${path}.${key}` : key));
}

const english = flatten(en);
const bangla = new Map(flatten(bn));

test("both languages have exactly the same pieces of text", () => {
  assert.deepEqual([...bangla.keys()].sort(), english.map(([path]) => path).sort());
  assert.ok(english.length > 300);
});

test("nothing was left in English in the Bangla version", () => {
  // These are names or codes that stay as they are.
  const kept = new Set(["one.trx", "today.unusual."]);
  const forgotten = [...bangla].filter(([path, text]) => !kept.has(path) && !/[\u0980-\u09ff]/.test(text));
  assert.deepEqual(forgotten, []);
});

test("Bangla text never mixes in English digits", () => {
  const sampled = flatten(bn).filter(([, text]) => /[013-9]/.test(text)); // 2 is the sample value
  assert.deepEqual(sampled, []);
});

test("the developer is named the same way in both", () => {
  for (const words of [en, bn]) {
    assert.match(words.cover.credit, /Mahmudul Hasan Pulok/);
    assert.match(words.settings.version("1"), /Mahmudul Hasan Pulok/);
  }
});

test("no text has a long dash, a double space or a leftover blank", () => {
  for (const [path, text] of [...english, ...bangla])
    assert.ok(!/[—–]| {2}|undefined|NaN/.test(text), `${path}: ${text}`);
});
