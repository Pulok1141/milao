const PATHS = {
  today: "M4 20V10M10 20V4M16 20v-7M21 20H2",
  cases: "M4 6h16M4 12h10M4 18h7M15.5 17.5l2 2 4-4.5",
  books: "M5 4h12a2 2 0 0 1 2 2v14H7a2 2 0 0 1-2-2zM5 17.5A2 2 0 0 1 7 16h12M9 8h6",
  report: "M6 3h9l4 4v14H6zM15 3v4h4M9.5 12h6M9.5 16h6",
  files: "M12 15V4M8 8l4-4 4 4M4 15v5h16v-5",
  accuracy: "M12 21a9 9 0 1 1 9-9M12 16a4 4 0 1 1 4-4M12 12l8-8M17 4h3v3",
  history: "M4 12a8 8 0 1 0 2.5-5.8M4 4v4h4M12 8v4.5l3 2",
  settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.8v4.4M9 14.8v4.4",
  ask: "M4 5h16v11H11l-4.5 4v-4H4zM9 10.5h.01M12 10.5h.01M15 10.5h.01",
  more: "M4 7h16M4 12h16M4 17h16",
  close: "M6 6l12 12M18 6 6 18",
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4",
  moon: "M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5",
  auto: "M3 5h18v11H3zM9 20h6M12 16v4",
  send: "M4 12 20 4l-5 16-3.5-6.5z",
  lock: "M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" width="22" height="22" aria-hidden>
      <path d={PATHS[name]} />
    </svg>
  );
}
