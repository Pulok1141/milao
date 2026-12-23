import { useState } from "react";
import type { Session } from "../App.tsx";
import { type ApiError, type Insights, type Run, type Summary, post } from "../api.ts";
import { Columns, Figure } from "../charts.tsx";
import { count, decimal, onDay, taka, takaShort, weekday, when } from "../format.ts";
import { useApi, useCountUp } from "../hooks.ts";
import { t } from "../i18n/index.ts";
import { Loading } from "../logo.tsx";
import { Link, Page, Problem } from "../parts.tsx";

export function Today({ session }: { session: Session }) {
  const { data, error, reload } = useApi<Summary>("/summary");
  const ahead = useApi<Insights>("/insights");
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState<Run | null>(null);
  const [failed, setFailed] = useState<ApiError | null>(null);

  const found = session.setup.kinds.flatMap((kind) => {
    const total = data?.kinds[kind];
    return total ? [{ kind, ...total }] : [];
  });
  const cases = found.reduce((sum, k) => sum + k.count, 0);
  const amount = found.reduce((sum, k) => sum + k.amount, 0);
  const largest = Math.max(...found.map((k) => k.amount));
  const running = useCountUp(amount);

  if (error) return <Problem error={error} />;
  if (!data) return <Loading label={t.common.loading} />;

  async function reconcile() {
    setBusy(true);
    setFailed(null);
    try {
      setReport(await post<Run>("/runs"));
      await Promise.all([reload(), ahead.reload()]);
    } catch (problem) {
      setFailed(problem as ApiError);
    }
    setBusy(false);
  }

  const { reference = 0, scored = 0, human = 0 } = data.matches;
  const last = data.last_run;
  const seconds = report ? decimal(report.seconds) : "";

  return (
    <Page
      title={cases ? t.today.offBy(taka(running)) : last ? t.today.allGood : t.today.nothingYet}
      aside={
        session.canEdit && (
          <button type="button" className="primary" onClick={reconcile} disabled={busy}>
            {busy ? t.today.reconciling : t.today.reconcile}
          </button>
        )
      }
    >
      {failed && <Problem error={failed} />}
      <p className="lead" aria-live="polite">
        {report
          ? report.new_matches || report.opened || report.cleared
            ? t.today.done(
                seconds,
                report.new_matches,
                count(report.new_matches),
                report.opened,
                count(report.opened),
                count(report.cleared),
              )
            : t.today.unchanged(seconds)
          : last
            ? t.today.summary(cases, count(cases), count(last.orders), when(last.as_of))
            : t.today.start}
        {data.pending > 0 && (
          <>
            {" "}
            <Link href="/cases?status=pending">{t.today.pending(data.pending, count(data.pending))}</Link>
          </>
        )}
      </p>

      {found.length > 0 && (
        <table className="ledger problems">
          <thead>
            <tr>
              <th scope="col">{t.common.problem}</th>
              <th scope="col" className="num">{t.today.cases}</th>
              <th scope="col" className="num">{t.common.amount}</th>
            </tr>
          </thead>
          <tbody>
            {found.map(({ kind, count: n, amount: money }) => (
              <tr key={kind}>
                <th scope="row">
                  <Link href={`/cases?kind=${kind}`}>{t.kinds[kind].name}</Link>
                  <p>{t.kinds[kind].meaning}</p>
                </th>
                <td className="num">{count(n)}</td>
                <td className="num">
                  {taka(money)}
                  <span className="share" aria-hidden>
                    <span style={{ width: `${(money / largest) * 100}%` }} />
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {ahead.error && <Problem error={ahead.error} />}
      {ahead.data && last && <Outlook data={ahead.data} session={session} />}

      <div className="columns">
        <section className="panel">
          <h2>{t.today.owed}</h2>
          <table className="ledger">
            <thead>
              <tr>
                <th scope="col">{t.common.provider}</th>
                <th scope="col" className="num">{t.today.notPaidOut}</th>
                <th scope="col" className="num">{t.today.claimedBack}</th>
              </tr>
            </thead>
            <tbody>
              {data.providers.map((p) => (
                <tr key={p.code}>
                  <th scope="row">{p.name}</th>
                  <td className="num">{taka(p.owed)}</td>
                  <td className="num">{p.claimed ? taka(p.claimed) : t.common.none}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="panel">
          <h2>{t.today.howMatched}</h2>
          <table className="ledger">
            <thead>
              <tr>
                <th scope="col">{t.today.matchedBy}</th>
                <th scope="col" className="num">{t.today.paymentsHeading}</th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  [t.today.byReference, reference],
                  [t.today.byMilao, scored],
                  [t.today.byPerson, human],
                  [t.today.notMatched, data.payments - reference - scored - human],
                ] as const
              ).map(([name, n]) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  <td className="num">{count(n)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </Page>
  );
}

const sum = (amounts: Record<string, number>) => Object.values(amounts).reduce((a, b) => a + b, 0);

function Outlook({ data, session }: { data: Insights; session: Session }) {
  const odd = data.daily.filter((d) => d.odd).length;
  const late = sum(data.expected.late);
  const name = (code: string) => session.setup.providers[code] ?? code;
  const each = (providers: Record<string, number>) =>
    Object.entries(providers).map(([code, money]) => (
      <span key={code} className="tip-row">
        <strong>{taka(money)}</strong> {name(code)}
      </span>
    ));

  return (
    <div className="columns charts">
      <Figure
        title={t.today.received}
        note={t.today.receivedNote(odd, count(odd))}
        legend={
          odd > 0 && (
            <ul className="legend">
              <li>
                <i className="key" /> {t.today.ordinaryDay}
              </li>
              <li>
                <i className="key marked" /> {t.today.unusualDay}
              </li>
            </ul>
          )
        }
        table={
          <table className="ledger">
            <thead>
              <tr>
                <th scope="col">{t.common.day}</th>
                <th scope="col" className="num">{t.today.paymentsHeading}</th>
                <th scope="col" className="num">{t.common.amount}</th>
              </tr>
            </thead>
            <tbody>
              {[...data.daily].reverse().map((d) => (
                <tr key={d.day}>
                  <th scope="row">
                    {onDay(d.day)}
                    {d.odd && <span className="quiet"> {t.today.unusual[d.odd]}</span>}
                  </th>
                  <td className="num">{count(d.payments)}</td>
                  <td className="num">{taka(d.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        }
      >
        <Columns
          label={t.today.received}
          axis={takaShort}
          every={7}
          data={data.daily.map((d) => ({
            key: d.day,
            label: onDay(d.day),
            value: d.amount,
            marked: d.odd !== "",
            tip: (
              <>
                <strong>{taka(d.amount)}</strong>
                <span>
                  {onDay(d.day)}, {t.today.payments(d.payments, count(d.payments))}
                </span>
                {d.odd && <span>{t.today.unusual[d.odd]}</span>}
              </>
            ),
          }))}
        />
      </Figure>

      <Figure
        title={t.today.expected}
        note={
          <>
            {t.today.expectedNote(taka(data.expected.total))}{" "}
            {late > 0 && <Link href="/cases?kind=not_settled">{t.today.late(taka(late))}</Link>}
          </>
        }
        table={
          <table className="ledger">
            <thead>
              <tr>
                <th scope="col">{t.common.day}</th>
                <th scope="col">{t.common.provider}</th>
                <th scope="col" className="num">{t.common.amount}</th>
              </tr>
            </thead>
            <tbody>
              {data.expected.days.flatMap((d) => {
                const rows = Object.entries(d.providers);
                if (!rows.length)
                  return [
                    <tr key={d.day}>
                      <th scope="row">{onDay(d.day)}</th>
                      <td className="quiet">{t.today.nothingDue}</td>
                      <td />
                    </tr>,
                  ];
                return rows.map(([code, money]) => (
                  <tr key={d.day + code}>
                    <th scope="row">{onDay(d.day)}</th>
                    <td>{name(code)}</td>
                    <td className="num">{taka(money)}</td>
                  </tr>
                ));
              })}
            </tbody>
          </table>
        }
      >
        <Columns
          label={t.today.expected}
          axis={takaShort}
          capped={(d) => takaShort(d.value)}
          data={data.expected.days.map((d) => ({
            key: d.day,
            label: weekday(d.day),
            value: sum(d.providers),
            tip: (
              <>
                <span>
                  {weekday(d.day)}, {onDay(d.day)}
                </span>
                {sum(d.providers) ? each(d.providers) : <span>{t.today.nothingDue}</span>}
              </>
            ),
          }))}
        />
      </Figure>
    </div>
  );
}
