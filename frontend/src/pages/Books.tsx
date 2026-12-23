import type { Session } from "../App.tsx";
import type { Books as BooksData } from "../api.ts";
import { count, digits, taka, when } from "../format.ts";
import { useApi } from "../hooks.ts";
import { t } from "../i18n/index.ts";
import { Loading } from "../logo.tsx";
import { Page, Problem, accountName, useSealCheck } from "../parts.tsx";

export function Books({ session }: { session: Session }) {
  const { data, error } = useApi<BooksData>("/books");
  const seal = useSealCheck("/books/verify");
  if (error) return <Problem error={error} />;
  if (!data) return <Loading label={t.common.loading} />;
  const name = (code: string) => accountName(code, session.setup.providers);

  return (
    <Page title={t.pages.books} aside={seal.button}>
      <p className="lead">{t.books.lead}</p>
      {seal.result}
      <div className="columns books">
        <section>
          <h2>{t.books.balances}</h2>
          {Object.keys(data.balances).length ? (
            <Balances balances={data.balances} name={name} />
          ) : (
            <p className="quiet">{t.books.empty}</p>
          )}
        </section>
        <section>
          <h2>{t.books.latest}</h2>
          <ol className="entries">
            {data.entries.map((e) => (
              <li key={e.seq}>
                <p className="entry-head">
                  <strong>{memo(e.memo)}</strong>
                  <span className="quiet">{t.books.entry(count(e.seq), when(e.at), e.posted_by)}</span>
                </p>
                {Object.entries(e.lines).map(([code, amount]) => (
                  <p key={code} className={amount < 0 ? "line credit" : "line"}>
                    <span>{name(code)}</span>
                    <span className="num">{taka(Math.abs(amount))}</span>
                  </p>
                ))}
              </li>
            ))}
          </ol>
          {data.entries.length === 40 && <p className="quiet">{t.books.showing(digits(40))}</p>}
        </section>
      </div>
    </Page>
  );
}

export function Balances({ balances, name }: { balances: Record<string, number>; name: (code: string) => string }) {
  const rows = Object.entries(balances).sort(([a], [b]) => name(a).localeCompare(name(b)));
  const total = (sign: 1 | -1) => rows.reduce((sum, [, amount]) => sum + Math.max(0, sign * amount), 0);
  return (
    <table className="ledger">
      <thead>
        <tr>
          <th scope="col">{t.books.account}</th>
          <th scope="col" className="num">{t.books.debit}</th>
          <th scope="col" className="num">{t.books.credit}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([code, amount]) => (
          <tr key={code}>
            <th scope="row">{name(code)}</th>
            <td className="num">{amount > 0 && taka(amount)}</td>
            <td className="num">{amount < 0 && taka(-amount)}</td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr>
          <th scope="row">{t.books.total}</th>
          <td className="num">{taka(total(1))}</td>
          <td className="num">{taka(total(-1))}</td>
        </tr>
      </tfoot>
    </table>
  );
}

/** "ORD-11829: refund customer" is stored in English and shown in the reader's language. */
function memo(text: string): string {
  const [subject, action] = text.split(": ");
  const known = Object.entries(t.actions).find(([code]) => code.replaceAll("_", " ") === action);
  if (subject && known) return `${subject}: ${known[1].done}`;
  return t.books.memos[text] ?? text.charAt(0).toUpperCase() + text.slice(1);
}
