import { useEffect, useState } from "react";
import type { Session } from "../App.tsx";
import { type Action, type ApiError, type HistoryList, type HistoryRow, type Role, get } from "../api.ts";
import { count, digits, monthName, when } from "../format.ts";
import { t } from "../i18n/index.ts";
import { Loading } from "../logo.tsx";
import { Link, Page, Problem, useSealCheck } from "../parts.tsx";

const PAGE = 50;

export function History({ session }: { session: Session }) {
  const [action, setAction] = useState("");
  const [list, setList] = useState<HistoryList | null>(null);
  const [ended, setEnded] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const seal = useSealCheck("/history/verify");

  async function load(before = 0) {
    setError(null);
    try {
      const next = await get<HistoryList>(`/history?${new URLSearchParams({ action, before: String(before) })}`);
      setEnded(next.rows.length < PAGE);
      setList((now) => (before && now ? { ...next, rows: [...now.rows, ...next.rows] } : next));
    } catch (problem) {
      setError(problem as ApiError);
    }
  }
  useEffect(() => {
    void load();
  }, [action]);

  if (!list) return error ? <Problem error={error} /> : <Loading label={t.common.loading} />;
  return (
    <Page title={t.pages.history} aside={seal.button}>
      <p className="lead">{t.history.lead}</p>
      {!list.everyone && <p className="quiet">{t.history.own}</p>}
      {seal.result}
      <div className="filters">
        <select aria-label={t.history.filter} value={action} onChange={(e) => setAction(e.target.value)}>
          <option value="">{t.history.all}</option>
          {list.actions.map((a) => (
            <option key={a} value={a}>
              {t.happened[a]}
            </option>
          ))}
        </select>
      </div>
      {error && <Problem error={error} />}
      {list.rows.length === 0 && <p className="quiet">{t.history.empty}</p>}
      <ol className="history">
        {list.rows.map((row) => (
          <li key={row.seq}>
            <span className="quiet num">{when(row.at)}</span>
            <div>
              <strong>{t.happened[row.action]}</strong> <About row={row} />
              <p className="quiet">{person(row.who)}</p>
            </div>
          </li>
        ))}
      </ol>
      {!ended && list.rows.length > 0 && (
        <button type="button" onClick={() => load(list.rows.at(-1)!.seq)}>
          {t.history.older}
        </button>
      )}
    </Page>
  );

  function person(who: string): string {
    if (who === "command line") return t.history.commandLine;
    if (!who.includes("@")) return t.history.program;
    return session.setup.demo_accounts.find((p) => p.email === who)?.name ?? who;
  }
}

const FILES = ["orders", "payments", "settlements", "deposits"] as const;

function About({ row }: { row: HistoryRow }) {
  const { action, subject, detail: d } = row;
  const words = t.history.detail;
  const n = (key: string) => count(Number(d[key] ?? 0));
  const role = (key: string) => t.roles[d[key] as Role]?.name ?? String(d[key]);
  switch (action) {
    case "decided":
    case "proposed":
    case "approved":
    case "sent_back":
    case "phone_seen": {
      const decision = t.actions[d.decision as Action]?.done;
      return (
        <>
          <Link href={`/cases/${subject}`}>{t.history.case(digits(subject))}</Link>
          {decision && <span className="quiet">, {decision}</span>}
        </>
      );
    }
    case "signed_in":
    case "signed_out":
    case "device_signed_out":
      return <span className="quiet">{deviceName(subject)}</span>;
    case "reconciled":
      return <span className="quiet">{words.run(n("matched"), n("opened"))}</span>;
    case "imported": {
      const kind = FILES.find((k) => k === subject);
      return (
        <span className="quiet">
          {kind ? t.files.kinds[kind].name : subject}, {words.counts(n("added"), n("updated"))}
        </span>
      );
    }
    case "recovery_used":
      return <span className="quiet">{words.left(n("left"))}</span>;
    case "person_added":
      return (
        <span className="quiet">
          {subject}, {words.role(role("role"))}
        </span>
      );
    case "role_changed":
      return (
        <span className="quiet">
          {subject}, {words.change(role("old"), role("new"))}
        </span>
      );
    case "exported":
      return (
        <span className="quiet">
          {subject.startsWith("report ")
            ? `${t.pages.report}, ${monthName(subject.slice(7))}`
            : `${t.pages.cases}, ${words.rows(n("rows"))}`}
        </span>
      );
    default:
      return <span className="quiet">{subject}</span>;
  }
}

/** "Chrome on Windows", worded for the reader. */
export function deviceName(device: string): string {
  const [browser, system] = device.split(" on ");
  return browser && system ? t.history.device(browser, system) : t.history.unknownDevice;
}
