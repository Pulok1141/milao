import { type Lang, lang } from "./i18n/index.ts";

/** Numbers, money and dates the way people here write them: ৳1,23,456 and ৳১,২৩,৪৫৬. */
const whole = {
  en: new Intl.NumberFormat("en-IN"),
  bn: new Intl.NumberFormat("bn-BD"),
};
const decimals = (digits: number, language: Lang) =>
  new Intl.NumberFormat(language === "bn" ? "bn-BD" : "en-IN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });

export const count = (n: number, language: Lang = lang) => whole[language].format(n);
export const decimal = (n: number, digits = 1, language: Lang = lang) => decimals(digits, language).format(n);
export const percent = (share: number, digits = 1, language: Lang = lang) =>
  `${decimal(share * 100, digits, language)}%`;

/** Digits only: "ORD 12" stays as it is in English and becomes "ORD ১২" in Bangla. */
export const digits = (text: string | number, language: Lang = lang) =>
  language === "bn" ? String(text).replace(/\d/g, (d) => "০১২৩৪৫৬৭৮৯"[Number(d)]!) : String(text);

/** 12345678 paisa -> ৳1,23,456.78. Paisa are left off when they are zero. */
export function taka(paisa: number, language: Lang = lang): string {
  const size = Math.abs(paisa);
  const rest = size % 100;
  const part = rest ? `.${digits(String(rest).padStart(2, "0"), language)}` : "";
  return `${paisa < 0 ? "−" : ""}৳${count(Math.floor(size / 100), language)}${part}`;
}

/** Short enough for a chart's axis: ৳50K, ৳2L (lakh), ৳1.5Cr (crore). */
export function takaShort(paisa: number, language: Lang = lang): string {
  const amount = paisa / 100;
  const units: [number, string, string][] = [
    [1e7, "Cr", " কোটি"],
    [1e5, "L", " লাখ"],
    [1e3, "K", " হাজার"],
  ];
  const unit = units.find(([size]) => amount >= size);
  if (!unit) return `৳${count(amount, language)}`;
  const value = Math.round((amount / unit[0]) * 10) / 10;
  return `৳${decimal(value, Number.isInteger(value) ? 0 : 1, language)}${language === "bn" ? unit[2] : unit[1]}`;
}

const WEEKDAYS = {
  en: ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
  bn: ["রবি", "সোম", "মঙ্গল", "বুধ", "বৃহঃ", "শুক্র", "শনি"],
};
const MONTHS = {
  en: ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
  bn: ["জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর"],
};
const SHORT_BN = ["জানু", "ফেব্রু", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টে", "অক্টো", "নভে", "ডিসে"];

const parts = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Dhaka",
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  hourCycle: "h23",
});

/** The clock on the wall in Dhaka, wherever the reader is. */
function dhaka(iso: string) {
  const found: Record<string, string> = {};
  for (const part of parts.formatToParts(new Date(iso))) found[part.type] = part.value;
  return {
    year: Number(found.year),
    month: Number(found.month) - 1,
    day: Number(found.day),
    hour: Number(found.hour),
    minute: found.minute!.padStart(2, "0"),
  };
}

/** 13 Dec, or ১৩ ডিসে */
export function onDay(iso: string, language: Lang = lang): string {
  const { day, month } = dhaka(iso);
  return `${digits(day, language)} ${language === "bn" ? SHORT_BN[month] : MONTHS.en[month]!.slice(0, 3)}`;
}

/** Sun, or রবি. The date alone decides it, so no time zone is involved. */
export function weekday(date: string, language: Lang = lang): string {
  return WEEKDAYS[language][new Date(`${date.slice(0, 10)}T00:00:00Z`).getUTCDay()]!;
}

/** 13 Dec, 2:05 pm, or ১৩ ডিসে, দুপুর ২:০৫ */
export function when(iso: string, language: Lang = lang): string {
  const { hour, minute } = dhaka(iso);
  const clock = `${hour % 12 || 12}:${minute}`;
  if (language === "en") return `${onDay(iso, language)}, ${clock} ${hour < 12 ? "am" : "pm"}`;
  return `${onDay(iso, language)}, ${partOfDay(hour)} ${digits(clock, language)}`;
}

function partOfDay(hour: number): string {
  if (hour < 4 || hour >= 20) return "রাত";
  if (hour < 6) return "ভোর";
  if (hour < 12) return "সকাল";
  if (hour < 15) return "দুপুর";
  if (hour < 18) return "বিকেল";
  return "সন্ধ্যা";
}

/** "2026-12" -> December 2026 */
export function monthName(month: string, language: Lang = lang): string {
  const [year = "", number = "1"] = month.split("-");
  return `${MONTHS[language][Number(number) - 1]} ${digits(year, language)}`;
}

export function thisMonth(): string {
  const { year, month } = dhaka(new Date().toISOString());
  return `${year}-${String(month + 1).padStart(2, "0")}`;
}
