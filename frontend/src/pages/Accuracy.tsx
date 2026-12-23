import { useState } from "react";
import type { Accuracy as AccuracyData, Kind } from "../api.ts";
import { Figure, Line } from "../charts.tsx";
import { count, decimal, percent, taka } from "../format.ts";
import { useApi } from "../hooks.ts";
import { t } from "../i18n/index.ts";
import { Loading } from "../logo.tsx";
import { Page, Problem, Scroll } from "../parts.tsx";

const SHOPS = ["live_sale", "normal", "messy"] as const;

export function Accuracy() {
  const { data, error } = useApi<AccuracyData>("/accuracy");
  const [chosen, setChosen] = useState<(typeof SHOPS)[number]>("live_sale");
  if (error) return <Problem error={error} />;
  if (!data) return <Loading label={t.common.loading} />;
  const s = data[chosen];
  const most = Math.max(...s.methods.map((m) => m.wrong_matches));
  const biggest = data.speed.at(-1);
  const points = s.curve.map((c) => ({ x: c.automatic, y: c.wrong_share }));
  const set = s.curve.reduce((best, c) =>
    Math.abs(c.threshold - data.threshold) < Math.abs(best.threshold - data.threshold) ? c : best,
  );

  return (
    <Page title={t.accuracy.title}>
      <p className="lead">{t.accuracy.lead(count(data.shops), count(data.orders_per_shop))}</p>
      <div className="tabs" role="group" aria-label={t.accuracy.kindOfShop}>
        {SHOPS.map((key) => (
          <button key={key} type="button" aria-pressed={key === chosen} onClick={() => setChosen(key)}>
            {t.accuracy.shops[key].name}
          </button>
        ))}
      </div>
      <p>{t.accuracy.shops[chosen].about}</p>

      <section>
        <h2>{t.accuracy.wrongTitle}</h2>
        <p className="quiet">{t.accuracy.wrongNote(count(s.hand_typed_payments))}</p>
        <table className="ledger bars">
          <thead>
            <tr>
              <th scope="col">{t.accuracy.method}</th>
              <th scope="col">{t.accuracy.wrong}</th>
              <th scope="col" className="num">{t.accuracy.wrongMoney}</th>
              <th scope="col" className="num">{t.accuracy.right}</th>
            </tr>
          </thead>
          <tbody>
            {s.methods.map((m, i) => (
              <tr key={m.method} className={i === s.methods.length - 1 ? "ours" : undefined}>
                <th scope="row">{t.accuracy.methods[m.method] ?? m.method}</th>
                <td>
                  <span className="bar-row">
                    <span className="bar" style={{ width: `${(m.wrong_matches / most) * 70}%` }} />
                    <span>
                      {count(m.wrong_matches)} <span className="quiet">({percent(m.wrong_share, 2)})</span>
                    </span>
                  </span>
                </td>
                <td className="num" data-label={t.accuracy.wrongMoney}>
                  {taka(m.wrong_paisa)}
                </td>
                <td className="num" data-label={t.accuracy.right}>
                  {percent(m.matched_correctly)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p>{t.accuracy.left(count(s.sent_to_a_person), percent(data.target_error, 2))}</p>
      </section>

      <Figure
        title={t.accuracy.curve}
        note={t.accuracy.curveNote}
        table={
          <table className="ledger">
            <thead>
              <tr>
                <th scope="col" className="num">{t.accuracy.automatic}</th>
                <th scope="col" className="num">{t.accuracy.wrongShare}</th>
              </tr>
            </thead>
            <tbody>
              {s.curve.map((c) => (
                <tr key={c.threshold}>
                  <td className="num">
                    {percent(c.automatic, 2)}
                    {c === set && <span className="quiet"> {t.accuracy.setting}</span>}
                  </td>
                  <td className="num">{percent(c.wrong_share, 3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        }
      >
        <Line
          key={chosen}
          data={points}
          chosen={{ x: set.automatic, y: set.wrong_share }}
          label={t.accuracy.curve}
          xAxis={(x) => percent(x, 0)}
          yAxis={(y) => percent(y, 3)}
          xLabel={t.accuracy.automatic}
          mark={t.accuracy.setting}
          tip={(p) => (
            <>
              <span className="tip-row">
                <strong>{percent(p.y, 3)}</strong> {t.accuracy.wrongShare}
              </span>
              <span className="tip-row">
                <strong>{percent(p.x, 2)}</strong> {t.accuracy.automatic}
              </span>
            </>
          )}
        />
      </Figure>

      <section>
        <h2>{t.accuracy.planted}</h2>
        <Scroll label={t.accuracy.planted}>
          <table className="ledger">
            <thead>
              <tr>
                <th scope="col">{t.common.problem}</th>
                <th scope="col" className="num">{t.accuracy.plantedN}</th>
                <th scope="col" className="num">{t.accuracy.foundN}</th>
                <th scope="col" className="num">{t.accuracy.referred}</th>
                <th scope="col" className="num">{t.accuracy.falseAlarms}</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(s.faults).map(([kind, f]) => (
                <tr key={kind}>
                  <th scope="row">{t.kinds[kind as Kind].name}</th>
                  <td className="num">{count(f.planted)}</td>
                  <td className="num">{count(f.found)}</td>
                  <td className="num">{count(f.referred)}</td>
                  <td className="num">{count(f.false)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      </section>

      {biggest && <p className="quiet">{t.accuracy.speed(count(biggest.orders), decimal(biggest.seconds, 0))}</p>}
    </Page>
  );
}
