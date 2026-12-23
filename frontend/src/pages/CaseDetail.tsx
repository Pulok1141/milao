import { type ReactNode, useState } from "react";
import type { Session } from "../App.tsx";
import {
  type Action,
  type ApiError,
  type CaseFull,
  type Evidence,
  type OrderSlip,
  type PaymentSlip,
  post,
} from "../api.ts";
import { count, digits, onDay, percent, taka, when } from "../format.ts";
import { useApi } from "../hooks.ts";
import { LANGS, type Lang, WORDS, lang, t } from "../i18n/index.ts";
import { Icon } from "../icons.tsx";
import { Loading } from "../logo.tsx";
import { Choice, CopyButton, Link, Problem, Scroll, TrxCompare } from "../parts.tsx";

interface Props {
  id: number;
  session: Session;
  back: string;
  onChange: () => void;
}

export function CaseDetail({ id, session, back, onChange }: Props) {
  const { data: item, error, setData } = useApi<CaseFull>(`/cases/${id}`);
  const [choice, setChoice] = useState("");
  const [note, setNote] = useState("");
  const [dismissing, setDismissing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<ApiError | null>(null);
  const [revealed, setRevealed] = useState(false);
  const [fresh, setFresh] = useState(false);

  if (error) return <Problem error={error} />;
  if (!item) return <Loading label={t.common.loading} />;

  async function send(path: string, body?: unknown) {
    setBusy(true);
    setFailed(null);
    try {
      setData(await post<CaseFull>(`/cases/${id}/${path}`, body));
      setRevealed(path === "reveal");
      if (path !== "reveal") {
        setNote("");
        setDismissing(false);
        setFresh(true);
        onChange();
      }
    } catch (problem) {
      setFailed(problem as ApiError);
    }
    setBusy(false);
  }
  const decide = (action: Action) => send("decide", { action, note, trx_id: action === "match" ? choice : "" });

  const words = t.kinds[item.kind];
  const canDecide = item.status === "open" && session.canEdit;
  const large = item.amount > session.setup.approval_limit;
  const overpaid = item.kind === "payout_mismatch" && (item.evidence.difference ?? 0) > 0;
  const actions = session.setup.actions[item.kind].filter((a) => !(overpaid && a === "claim_from_provider"));
  const provider = session.setup.providers[item.provider] ?? item.provider;
  const { order, payment } = item.evidence;
  const hasPhone = Boolean(order?.phone || payment?.phone);

  return (
    <article>
      <Link href={back} className="back">
        {t.one.back}
      </Link>
      <header className="case-head">
        <div>
          <h2>{words.name}</h2>
          <p className="quiet">{t.one.where(digits(item.id), provider, onDay(item.opened_at))}</p>
        </div>
        <strong className="case-amount">{taka(item.amount)}</strong>
      </header>
      <p>{words.meaning}</p>

      <EvidenceView evidence={item.evidence} choice={choice} onChoose={canDecide ? setChoice : undefined} />

      {hasPhone && session.canEdit && !revealed && (
        <p className="reveal">
          <button type="button" className="link" disabled={busy} onClick={() => send("reveal")}>
            <Icon name="lock" />
            {t.one.showPhone}
          </button>{" "}
          <span className="quiet">{t.one.showPhoneNote}</span>
        </p>
      )}

      {failed && <Problem error={failed} />}
      {canDecide && (
        <section className="decision">
          <h3>{overpaid ? t.one.overpaid : words.question}</h3>
          {dismissing ? (
            <>
              <label>
                {t.one.whyDismiss}
                <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={900} autoFocus />
              </label>
              <div className="buttons">
                <button type="button" className="primary" disabled={busy || !note.trim()} onClick={() => decide("dismiss")}>
                  {t.actions.dismiss.button}
                </button>
                <button type="button" onClick={() => setDismissing(false)}>
                  {t.cover.back}
                </button>
              </div>
            </>
          ) : (
            <>
              <div className="buttons">
                {actions.map((action, i) => (
                  <button
                    key={action}
                    type="button"
                    className={i === 0 ? "primary" : undefined}
                    disabled={busy || (action === "match" && !choice)}
                    onClick={() => decide(action)}
                  >
                    {t.actions[action].button}
                  </button>
                ))}
                <button type="button" disabled={busy} onClick={() => setDismissing(true)}>
                  {t.actions.dismiss.button}
                </button>
              </div>
              {large && <p className="quiet">{t.one.needsSecond(taka(session.setup.approval_limit))}</p>}
            </>
          )}
        </section>
      )}

      {item.status === "pending" && (
        <section className="decision">
          <h3>{t.one.proposed(t.actions[item.action as Action].button)}</h3>
          <p>
            {t.one.proposedBy(item.proposed_by)}
            {item.action_trx && t.one.withPayment(item.action_trx)}
            {lang === "bn" ? "।" : "."} {item.note}
          </p>
          {!session.is("approver") ? (
            <p className="quiet">{t.one.approverNeeded}</p>
          ) : item.proposed_by === session.user.email ? (
            <p className="quiet">{t.one.someoneElse}</p>
          ) : (
            <div className="buttons">
              <button type="button" className="primary" disabled={busy} onClick={() => send("approve")}>
                {t.one.approve}
              </button>
              <button type="button" disabled={busy} onClick={() => send("send-back")}>
                {t.one.sendBack}
              </button>
            </div>
          )}
        </section>
      )}

      {item.closed_at && (
        <section className={fresh ? "decision closed fresh" : "decision closed"}>
          <span className="stamp">{t.statuses[item.status]}</span>
          <div>
            {item.action && (
              <h3>
                {t.actions[item.action].done}
                {item.action_trx && `: ${item.action_trx}`}
              </h3>
            )}
            <p>
              {item.decided_by}, {when(item.closed_at)}
            </p>
            {item.note && <p>{item.note}</p>}
          </div>
        </section>
      )}
      {item.status === "open" && item.note && <p className="quiet">{item.note}</p>}

      <Message item={item} />
    </article>
  );
}

/** A message ready to send, in the reader's language or the customer's. */
function Message({ item }: { item: CaseFull }) {
  const [language, setLanguage] = useState<Lang>(lang);
  const text = item.message[language];
  return (
    <details className="message">
      <summary>{t.one.message(item.message.to[lang])}</summary>
      <Choice
        label={t.one.messageLang}
        value={language}
        onChange={setLanguage}
        options={LANGS.map((l) => [l, <span lang={l}>{WORDS[l].language}</span>] as const)}
      />
      <p lang={language} className="letter">
        {text}
      </p>
      <div className="buttons">
        <CopyButton text={text} />
      </div>
    </details>
  );
}

function EvidenceView({
  evidence: e,
  choice,
  onChoose,
}: {
  evidence: Evidence;
  choice: string;
  onChoose?: (trx: string) => void;
}) {
  if (e.candidates && e.order) {
    const strongest = Math.max(...e.candidates.flatMap((p) => Object.values(p.why ?? {}).map(Math.abs)));
    return (
      <>
        <Slips>
          <OrderCard order={e.order} title={t.one.yourOrder} />
        </Slips>
        <fieldset className="candidates">
          <legend>
            {t.one.possible(e.candidates.length, count(e.candidates.length))}
            {e.other_candidates ? t.one.lessLikely(count(e.other_candidates)) : ""}
          </legend>
          {e.candidates.map((p) => (
            <div key={p.trx_id} className="candidate">
              <label>
                {onChoose && (
                  <input type="radio" name="payment" checked={choice === p.trx_id} onChange={() => onChoose(p.trx_id)} />
                )}
                <span className="candidate-body">
                  <span className="candidate-top">
                    <strong>{p.trx_id}</strong>
                    <span className="num">{taka(p.amount)}</span>
                  </span>
                  <span className="quiet">{compare(e.order!, p)}</span>
                </span>
                <span className="chance">
                  <span className="num">{percent(p.probability ?? 0, 0)}</span>
                  <span className="quiet">{t.one.sure}</span>
                </span>
              </label>
              {p.why && <Why clues={p.why} strongest={strongest} />}
            </div>
          ))}
        </fieldset>
      </>
    );
  }
  if (e.settlement) {
    const s = e.settlement;
    return (
      <>
        <Slips>
          <Slip title={t.one.payoutNote}>
            <Line name={t.one.batch}>{s.batch}</Line>
            <Line name={t.one.payments}>{count(s.payments)}</Line>
            <Line name={t.one.collected}>{taka(s.gross)}</Line>
            <Line name={t.one.feeTaken} wrong={e.agreed_fee !== undefined}>
              {taka(s.fee)}
            </Line>
            <Line name={t.one.sentToBank}>{taka(s.net)}</Line>
          </Slip>
          {e.deposit && (
            <Slip title={t.one.yourBank}>
              <Line name={t.one.receivedOn}>{e.deposit.deposited_on ? onDay(e.deposit.deposited_on) : t.one.never}</Line>
              <Line name={t.one.received} wrong>
                {taka(e.deposit.amount)}
              </Line>
              <Line name={t.one.difference} wrong>
                {taka(e.difference ?? 0)}
              </Line>
            </Slip>
          )}
          {e.agreed_fee !== undefined && (
            <Slip title={t.one.agreement}>
              <Line name={t.one.agreedRate}>{percent((e.agreed_fee_bps ?? 0) / 10000, 2)}</Line>
              <Line name={t.one.feeAtRate} wrong>
                {taka(e.agreed_fee)}
              </Line>
              <Line name={t.one.affected}>{count(e.overcharged_payments ?? 0)}</Line>
            </Slip>
          )}
        </Slips>
        {e.examples && (
          <Scroll label={t.one.affected}>
            <table className="ledger">
              <thead>
                <tr>
                  <th scope="col">{t.one.example}</th>
                  <th scope="col" className="num">{t.common.amount}</th>
                  <th scope="col" className="num">{t.one.feeTaken}</th>
                  <th scope="col" className="num">{t.one.agreed}</th>
                </tr>
              </thead>
              <tbody>
                {e.examples.map((x) => (
                  <tr key={x.trx_id}>
                    <th scope="row">{x.trx_id}</th>
                    <td className="num">{taka(x.gross)}</td>
                    <td className="num">{taka(x.fee)}</td>
                    <td className="num">{taka(x.agreed_fee)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        )}
      </>
    );
  }
  const { order, payment } = e;
  // Worth showing letter by letter only when the customer mistyped it.
  const typed =
    order?.channel === "manual" &&
    payment &&
    order.claimed_trx &&
    order.claimed_trx.toUpperCase() !== payment.trx_id &&
    !e.second_payment;
  return (
    <>
      <Slips>
        {order && <OrderCard order={order} title={t.one.yourOrder} other={payment} />}
        {payment && (
          <PaymentCard
            payment={payment}
            title={e.second_payment ? t.one.firstPayment : t.one.walletPayment}
            other={order}
            fromSameOrder={!e.other_order}
          />
        )}
        {!payment && order && (
          <Slip title={t.one.walletPayment}>
            <p className="missing">{t.one.nothingFits}</p>
          </Slip>
        )}
        {e.second_payment && <PaymentCard payment={e.second_payment} title={t.one.secondPayment} />}
        {e.other_order && <OrderCard order={e.other_order} title={t.one.otherOrder} />}
        {e.refund_promised !== undefined && (
          <Slip title={t.one.refund}>
            <Line name={t.one.promised}>{taka(e.refund_promised)}</Line>
            <Line name={t.one.sent} wrong>
              {taka(e.refund_sent ?? 0)}
            </Line>
          </Slip>
        )}
        {e.due_on && (
          <Slip title={t.one.payout}>
            <Line name={t.one.due}>{onDay(e.due_on)}</Line>
            <Line name={t.one.lateBy} wrong>
              {t.one.days(e.days_late ?? 0, count(e.days_late ?? 0))}
            </Line>
            <Line name={t.one.paidSoFar}>{taka(e.settled ?? 0)}</Line>
          </Slip>
        )}
      </Slips>
      {typed && <TrxCompare typed={order.claimed_trx} real={payment.trx_id} />}
    </>
  );
}

/** What pushed the score up or down. The parts add up exactly, because the model is linear. */
function Why({ clues, strongest }: { clues: Record<string, number>; strongest: number }) {
  return (
    <details className="why">
      <summary>{t.one.why}</summary>
      <p className="quiet">{t.one.whyNote}</p>
      <ul>
        {Object.entries(clues).map(([clue, exact]) => {
          const points = Math.abs(exact) < 0.05 ? 0 : exact;
          return (
            <li key={clue}>
              <span>{t.one.clues[clue] ?? clue}</span>
              <span className="scale" aria-hidden>
                <span
                  className={points < 0 ? "minus" : "plus"}
                  style={{ width: points ? `${Math.max(2, (Math.abs(points) / strongest) * 50)}%` : 0 }}
                />
              </span>
              <span className="quiet">{!points ? t.one.neither : points < 0 ? t.one.against : t.one.for}</span>
            </li>
          );
        })}
      </ul>
    </details>
  );
}

function compare(order: OrderSlip, p: PaymentSlip): string {
  const gap = p.amount - order.amount;
  const facts = [
    gap === 0 ? t.one.sameAmount : gap < 0 ? t.one.less(taka(-gap)) : t.one.more(taka(gap)),
    p.same_phone ? t.one.samePhone : t.one.otherPhone(digits(p.phone)),
  ];
  const minutes = Math.round((Date.parse(p.at) - Date.parse(order.at)) / 60000);
  const size = Math.abs(minutes);
  const hours = Math.round(size / 60);
  if (size < 1) facts.push(t.one.sameTime);
  else if (size < 60) facts.push(t.one.minutes(size, count(size), minutes < 0));
  else facts.push(t.one.hours(hours, count(hours), minutes < 0));
  const text = facts.join(", ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function Slips({ children }: { children: ReactNode }) {
  return <div className="slips">{children}</div>;
}

function Slip({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="slip">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

function Line({ name, wrong, children }: { name: string; wrong?: boolean; children: ReactNode }) {
  return (
    <p className={wrong ? "line wrong" : "line"}>
      <span>{name}</span>
      <span>{children}</span>
    </p>
  );
}

function OrderCard({ order: o, title, other }: { order: OrderSlip; title: string; other?: PaymentSlip }) {
  return (
    <Slip title={title}>
      <Line name={t.one.order}>{o.ref}</Line>
      <Line name={t.common.amount} wrong={other && other.amount !== o.amount}>
        {taka(o.amount)}
      </Line>
      <Line name={t.one.trxGiven}>{o.claimed_trx || (o.channel === "manual" ? t.common.none : t.one.checkout)}</Line>
      <Line name={t.one.phone}>{digits(o.phone) || t.common.none}</Line>
      <Line name={t.one.placed}>{when(o.at)}</Line>
      <Line name={t.one.marked} wrong={other && o.status === "unpaid"}>
        {o.status === "paid" ? t.one.paid : t.one.unpaid}
      </Line>
    </Slip>
  );
}

function PaymentCard({
  payment: p,
  title,
  other,
  fromSameOrder = true,
}: {
  payment: PaymentSlip;
  title: string;
  other?: OrderSlip;
  fromSameOrder?: boolean;
}) {
  return (
    <Slip title={title}>
      {p.order_ref && <Line name={t.one.order}>{p.order_ref}</Line>}
      <Line name={t.common.amount} wrong={other && other.amount !== p.amount}>
        {taka(p.amount)}
      </Line>
      <Line name={t.one.trx}>{p.trx_id}</Line>
      <Line name={t.one.phone} wrong={!fromSameOrder && other && !p.same_phone}>
        {digits(p.phone) || t.common.none}
      </Line>
      <Line name={t.one.arrived}>{when(p.at)}</Line>
    </Slip>
  );
}
