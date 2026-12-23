import { useState } from "react";
import type { Session } from "../App.tsx";
import { type ApiError, type Report as ReportData, download } from "../api.ts";
import { count, monthName, taka, thisMonth, when } from "../format.ts";
import { useApi } from "../hooks.ts";
import { lang, t } from "../i18n/index.ts";
import { Loading, Mark } from "../logo.tsx";
import { Page, Problem, Scroll, accountName } from "../parts.tsx";
import { Balances } from "./Books.tsx";

/** The twelve months an accountant is likely to want, newest first. */
function months(): string[] {
  const [year = 0, month = 1] = thisMonth().split("-").map(Number);
  return Array.from({ length: 12 }, (_, back) => {
    const at = year * 12 + month - 1 - back;
    return `${Math.floor(at / 12)}-${String((at % 12) + 1).padStart(2, "0")}`;
  });
}

export function Report({ session }: { session: Session }) {
  const [month, setMonth] = useState(thisMonth);
  const { data, error } = useApi<ReportData>(`/report?month=${month}`);
  const [failed, setFailed] = useState<ApiError | null>(null);
  const providers = Object.values(data?.providers ?? {});
  const total = (key: "received" | "payments" | "refunded" | "fee" | "paid_out") =>
    providers.reduce((sum, p) => sum + p[key], 0);
  const problems = session.setup.kinds.flatMap((kind) => {
    const found = data?.problems[kind];
    return found?.found ? [{ kind, ...found }] : [];
  });

  return (
    <Page
      title={t.pages.report}
      aside={
        <div className="buttons">
          <button
            type="button"
            onClick={() => {
              setFailed(null);
              download(`/report.xlsx?month=${month}&lang=${lang}`, `milao-${month}.xlsx`).catch(setFailed);
            }}
          >
            {t.report.excel}
          </button>
          <button type="button" onClick={() => print()} disabled={!data}>
            {t.report.print}
          </button>
        </div>
      }
    >
      <p className="lead">{t.report.lead}</p>
      <label className="inline">
        {t.report.month}
        <select value={month} onChange={(e) => setMonth(e.target.value)}>
          {months().map((m) => (
            <option key={m} value={m}>
              {monthName(m)}
            </option>
          ))}
        </select>
      </label>
      {(failed ?? error) && <Problem error={(failed ?? error)!} />}
      {!data && !error && <Loading label={t.common.loading} />}
      {data && (
        <article className="sheet-paper panel">
          <header>
            <Mark size={44} />
            <div>
              <h2>{t.report.sheet(monthName(data.month))}</h2>
              <p className="quiet">{t.report.made(when(data.made_at))}</p>
            </div>
          </header>
          <section>
            <h3>{t.report.byProvider}</h3>
            <Scroll label={t.report.byProvider}>
              <table className="ledger">
                <thead>
                  <tr>
                    <th scope="col">{t.common.provider}</th>
                    <th scope="col" className="num">{t.report.payments}</th>
                    <th scope="col" className="num">{t.report.received}</th>
                    <th scope="col" className="num">{t.report.refunded}</th>
                    <th scope="col" className="num">{t.report.fees}</th>
                    <th scope="col" className="num">{t.report.paidOut}</th>
                  </tr>
                </thead>
                <tbody>
                  {providers.map((p) => (
                    <tr key={p.name}>
                      <th scope="row">{p.name}</th>
                      <td className="num">{count(p.payments)}</td>
                      <td className="num">{taka(p.received)}</td>
                      <td className="num">{taka(p.refunded)}</td>
                      <td className="num">{taka(p.fee)}</td>
                      <td className="num">{taka(p.paid_out)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <th scope="row">{t.books.total}</th>
                    <td className="num">{count(total("payments"))}</td>
                    <td className="num">{taka(total("received"))}</td>
                    <td className="num">{taka(total("refunded"))}</td>
                    <td className="num">{taka(total("fee"))}</td>
                    <td className="num">{taka(total("paid_out"))}</td>
                  </tr>
                </tfoot>
              </table>
            </Scroll>
          </section>
          <section>
            <h3>{t.report.problems}</h3>
            {problems.length === 0 ? (
              <p className="quiet">{t.report.noProblems}</p>
            ) : (
              <Scroll label={t.report.problems}>
                <table className="ledger">
                  <thead>
                    <tr>
                      <th scope="col">{t.common.problem}</th>
                      <th scope="col" className="num">{t.report.found}</th>
                      <th scope="col" className="num">{t.report.foundAmount}</th>
                      <th scope="col" className="num">{t.report.stillOpen}</th>
                      <th scope="col" className="num">{t.report.openAmount}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {problems.map((p) => (
                      <tr key={p.kind}>
                        <th scope="row">{t.kinds[p.kind].name}</th>
                        <td className="num">{count(p.found)}</td>
                        <td className="num">{taka(p.amount)}</td>
                        <td className="num">{count(p.open)}</td>
                        <td className="num">{taka(p.open_amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Scroll>
            )}
          </section>
          <section>
            <h3>{t.report.balances}</h3>
            <Balances balances={data.balances} name={(code) => accountName(code, session.setup.providers)} />
          </section>
          <section>
            <h3>{t.report.records}</h3>
            {data.books.ok && data.history.ok ? (
              <>
                <p>{t.report.booksOk(count(data.books.entries))}</p>
                <p>{t.report.historyOk(count(data.history.entries))}</p>
              </>
            ) : (
              <p className="problem">{t.report.notOk}</p>
            )}
          </section>
        </article>
      )}
    </Page>
  );
}
