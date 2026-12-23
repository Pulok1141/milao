import assert from "node:assert/strict";
import { test } from "node:test";
import { count, digits, monthName, onDay, percent, taka, takaShort, weekday, when } from "../src/format.ts";
import { ticks } from "../src/scale.ts";
import { align } from "../src/trx.ts";

test("money is grouped the way it is here, in either script", () => {
  assert.equal(taka(12345678, "en"), "৳1,23,456.78");
  assert.equal(taka(12345678, "bn"), "৳১,২৩,৪৫৬.৭৮");
  assert.equal(taka(131000, "en"), "৳1,310");
  assert.equal(taka(-5, "en"), "−৳0.05");
  assert.equal(count(2757, "bn"), "২,৭৫৭");
  assert.equal(percent(0.0005, 2, "bn"), "০.০৫%");
});

test("short money for the side of a chart", () => {
  const values = [0, 5_000_000, 20_000_000, 25_000_000, 1_500_000_000];
  assert.deepEqual(values.map((v) => takaShort(v, "en")), ["৳0", "৳50K", "৳2L", "৳2.5L", "৳1.5Cr"]);
  assert.equal(takaShort(25_000_000, "bn"), "৳২.৫ লাখ");
});

test("times are told by the clock in Dhaka", () => {
  const justAfterMidnight = "2026-12-20T18:05:00+00:00";
  assert.equal(onDay(justAfterMidnight, "en"), "21 Dec");
  assert.equal(when(justAfterMidnight, "en"), "21 Dec, 12:05 am");
  assert.equal(when(justAfterMidnight, "bn"), "২১ ডিসে, রাত ১২:০৫");
  assert.equal(when("2026-12-20T08:05:00Z", "bn"), "২০ ডিসে, দুপুর ২:০৫");
  assert.equal(weekday("2026-12-24", "en"), "Thu");
  assert.equal(weekday("2026-12-24", "bn"), "বৃহঃ");
  assert.equal(monthName("2026-12", "bn"), "ডিসেম্বর ২০২৬");
  assert.equal(digits("017•••••678", "bn"), "০১৭•••••৬৭৮");
});

test("chart scales use round numbers that cover the data", () => {
  assert.deepEqual(ticks(73.4), [0, 20, 40, 60, 80]);
  assert.deepEqual(ticks(0), [0]);
  assert.deepEqual(ticks(0.0021, 3), [0, 0.001, 0.002, 0.003]);
  for (const max of [1, 7, 99, 100, 12_345, 73_419_000]) {
    const scale = ticks(max);
    assert.ok(scale.at(-1)! >= max && scale.length <= 6, `${max}: ${scale}`);
  }
});

test("two TrxIDs line up around the character that differs", () => {
  const text = (cells: { char: string; same: boolean }[]) => cells.map((c) => (c.same ? c.char : `[${c.char}]`)).join("");
  const wrong = align("8N7OK2LM4X", "8N7QK2LM4X");
  assert.equal(text(wrong.top), "8N7[O]K2LM4X");
  assert.equal(text(wrong.bottom), "8N7[Q]K2LM4X");
  const short = align("8N7K2LM4X", "8N7QK2LM4X");
  assert.equal(text(short.top), "8N7[]K2LM4X");
  assert.equal(align("", "AB").bottom.length, 2);
});
