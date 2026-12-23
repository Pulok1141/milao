import { type FormEvent, type ReactNode, useState } from "react";
import { LanguageChoice, type Session, ThemeChoice } from "../App.tsx";
import {
  type ApiError,
  type Colleague,
  type Device,
  type Found,
  type Role,
  type User,
  get,
  patch,
  post,
  remove,
} from "../api.ts";
import { count, taka, when } from "../format.ts";
import { useApi } from "../hooks.ts";
import { t } from "../i18n/index.ts";
import { Mark } from "../logo.tsx";
import { CopyButton, Page, Problem } from "../parts.tsx";
import { deviceName } from "./History.tsx";

export function Settings({ session }: { session: Session }) {
  const shared = session.setup.public_demo;
  const health = useApi<{ version: string }>("/health");
  return (
    <Page title={t.pages.settings}>
      {shared && <p className="note">{t.settings.shared}</p>}
      <div className="settings">
        <Section title={t.settings.look}>
          <div className="field">
            <span>{t.settings.language}</span>
            <LanguageChoice />
          </div>
          <div className="field">
            <span>{t.settings.colours}</span>
            <ThemeChoice full />
          </div>
        </Section>
        {!shared && <Password session={session} />}
        {!shared && <TwoStep session={session} />}
        <Devices />
        {session.is("owner") && <People session={session} fixed={shared} />}
        {session.is("owner") && <Privacy />}
        <Section title={t.settings.about}>
          {health.data && <p>{t.settings.version(health.data.version)}</p>}
          <p>
            <a href="/api/docs" target="_blank" rel="noreferrer">
              {t.settings.api}
            </a>
          </p>
        </Section>
      </div>
    </Page>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="setting">
      <h2>{title}</h2>
      <div>{children}</div>
    </section>
  );
}

/** Run something, and keep whatever the server refuses on screen. */
function useAttempt() {
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  async function attempt(work: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (problem) {
      setError(problem as ApiError);
    }
    setBusy(false);
  }
  return { busy, attempt, problem: error && <Problem error={error} /> };
}

const field = (event: FormEvent<HTMLFormElement>, name: string) =>
  String(new FormData(event.currentTarget).get(name) ?? "");

function PasswordForm({ onDone, submit }: { onDone: (user: User) => void; submit: string }) {
  const { busy, attempt, problem } = useAttempt();
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const body = { old: field(event, "old"), new: field(event, "new") };
    void attempt(async () => {
      const user = await post<User>("/account/password", body);
      form.reset();
      onDone(user);
    });
  }
  return (
    <form onSubmit={save}>
      <label>
        {t.settings.oldPassword}
        <input name="old" type="password" autoComplete="current-password" required />
      </label>
      <label>
        {t.settings.newPassword}
        <input name="new" type="password" autoComplete="new-password" minLength={10} required />
        <span className="quiet">{t.settings.passwordHint}</span>
      </label>
      {problem}
      <button className="primary" disabled={busy}>
        {submit}
      </button>
    </form>
  );
}

function Password({ session }: { session: Session }) {
  const [done, setDone] = useState(false);
  return (
    <Section title={t.settings.password}>
      <PasswordForm
        submit={t.settings.changePassword}
        onDone={(user) => {
          session.setUser(user);
          setDone(true);
        }}
      />
      <div aria-live="polite">{done && <p className="good">{t.settings.passwordChanged}</p>}</div>
    </Section>
  );
}

/** Shown before anything else to someone still using the password an owner gave them. */
export function OwnPassword({ user, onDone }: { user: User; onDone: (user: User) => void }) {
  return (
    <main className="alone narrow">
      <Mark size={64} />
      <h1>{t.settings.ownPassword}</h1>
      <p className="quiet">
        {user.email}. {t.settings.ownPasswordNote}
      </p>
      <PasswordForm submit={t.settings.changePassword} onDone={onDone} />
    </main>
  );
}

interface Offer {
  secret: string;
  qr: { size: number; path: string };
}

function TwoStep({ session }: { session: Session }) {
  const { user, setUser } = session;
  const { busy, attempt, problem } = useAttempt();
  const [offer, setOffer] = useState<Offer | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [stopping, setStopping] = useState(false);

  const confirm = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const body = { secret: offer!.secret, code: field(event, "code") };
    void attempt(async () => {
      const reply = await post<{ recovery_codes: string[] }>("/account/two-step/on", body);
      setCodes(reply.recovery_codes);
      setOffer(null);
      setUser(await get<User>("/me"));
    });
  };
  const stop = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const body = { password: field(event, "password") };
    void attempt(async () => {
      setUser(await post<User>("/account/two-step/off", body));
      setStopping(false);
    });
  };

  return (
    <Section title={t.settings.twoStep}>
      {codes ? (
        <>
          <h3>{t.settings.recoveryTitle}</h3>
          <p>{t.settings.recovery}</p>
          <ul className="codes">
            {codes.map((code) => (
              <li key={code}>{code}</li>
            ))}
          </ul>
          <div className="buttons">
            <CopyButton text={codes.join("\n")} />
            <button type="button" className="primary" onClick={() => setCodes(null)}>
              {t.settings.saved}
            </button>
          </div>
        </>
      ) : offer ? (
        <form onSubmit={confirm}>
          <p>{t.settings.scan}</p>
          <svg className="qr" viewBox={`0 0 ${offer.qr.size} ${offer.qr.size}`} role="img" aria-label={t.settings.qr}>
            <path d={offer.qr.path} />
          </svg>
          <p className="quiet">
            {t.settings.cannotScan} <code>{offer.secret}</code>
          </p>
          <label>
            {t.cover.code}
            <input name="code" inputMode="numeric" autoComplete="one-time-code" maxLength={12} required autoFocus />
          </label>
          {problem}
          <div className="buttons">
            <button className="primary" disabled={busy}>
              {t.settings.confirm}
            </button>
            <button type="button" onClick={() => setOffer(null)}>
              {t.common.cancel}
            </button>
          </div>
        </form>
      ) : user.two_step ? (
        <>
          <p>{t.settings.twoStepOn(user.recovery_left, count(user.recovery_left))}</p>
          {stopping ? (
            <form onSubmit={stop}>
              <label>
                {t.settings.confirmPassword}
                <input name="password" type="password" autoComplete="current-password" required autoFocus />
              </label>
              {problem}
              <div className="buttons">
                <button className="primary" disabled={busy}>
                  {t.settings.turnOff}
                </button>
                <button type="button" onClick={() => setStopping(false)}>
                  {t.common.cancel}
                </button>
              </div>
            </form>
          ) : (
            <button type="button" onClick={() => setStopping(true)}>
              {t.settings.turnOff}
            </button>
          )}
        </>
      ) : (
        <>
          <p>{t.settings.twoStepOff}</p>
          {problem}
          <button
            type="button"
            disabled={busy}
            onClick={() => attempt(async () => setOffer(await post<Offer>("/account/two-step/offer")))}
          >
            {t.settings.turnOn}
          </button>
        </>
      )}
    </Section>
  );
}

function Devices() {
  const { data, error, reload } = useApi<Device[]>("/account/devices");
  const { busy, attempt, problem } = useAttempt();
  return (
    <Section title={t.settings.devices}>
      {error && <Problem error={error} />}
      {problem}
      <ul className="rows">
        {data?.toSorted((a, b) => Number(b.here) - Number(a.here)).map((d) => (
          <li key={d.id}>
            <div>
              <strong>{deviceName(d.device)}</strong>
              <p className="quiet">{d.here ? t.settings.here : t.settings.seen(when(d.seen_at))}</p>
            </div>
            {!d.here && (
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  attempt(async () => {
                    await remove(`/account/devices/${d.id}`);
                    await reload();
                  })
                }
              >
                {t.settings.signOutDevice}
              </button>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}

function People({ session, fixed }: { session: Session; fixed: boolean }) {
  const { data, error, reload, setData } = useApi<Colleague[]>("/people");
  const { busy, attempt, problem } = useAttempt();
  const [adding, setAdding] = useState(false);
  const [starting, setStarting] = useState<{ name: string; password: string } | null>(null);
  const { roles } = session.setup;

  const change = (id: number, body: { role?: Role; active?: boolean }) =>
    attempt(async () => setData(await patch<Colleague[]>(`/people/${id}`, body)));

  const add = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const body = { name: field(event, "name"), email: field(event, "email"), role: field(event, "role") };
    void attempt(async () => {
      const { starting_password } = await post<{ starting_password: string }>("/people", body);
      setStarting({ name: body.name, password: starting_password });
      setAdding(false);
      await reload();
    });
  };

  return (
    <Section title={t.settings.people}>
      <p>{t.settings.peopleNote}</p>
      {error && <Problem error={error} />}
      {problem}
      {starting && (
        <div className="note">
          <h3>{t.settings.starting(starting.name)}</h3>
          <p>
            <code>{starting.password}</code>
          </p>
          <p>{t.settings.startingNote}</p>
          <div className="buttons">
            <CopyButton text={starting.password} />
            <button type="button" onClick={() => setStarting(null)}>
              {t.common.close}
            </button>
          </div>
        </div>
      )}
      <ul className="rows">
        {data?.map((p) => {
          const me = p.email === session.user.email;
          return (
            <li key={p.id} className={p.active ? undefined : "off"}>
              <div>
                <strong>{p.name}</strong>
                <p className="quiet">
                  {p.email}. {!p.active ? t.settings.stopped : p.seen_at ? t.settings.seen(when(p.seen_at)) : t.settings.neverSeen}
                </p>
              </div>
              {me || fixed ? (
                <span>{t.roles[p.role].name}</span>
              ) : (
                <div className="buttons">
                  <select
                    aria-label={`${t.settings.role}, ${p.name}`}
                    value={p.role}
                    disabled={busy}
                    onChange={(e) => change(p.id, { role: e.target.value as Role })}
                  >
                    {roles.map((r) => (
                      <option key={r} value={r}>
                        {t.roles[r].name}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      attempt(async () => {
                        const reply = await post<{ starting_password: string }>(`/people/${p.id}/reset`);
                        setStarting({ name: p.name, password: reply.starting_password });
                      })
                    }
                  >
                    {t.settings.reset}
                  </button>
                  <button type="button" disabled={busy} onClick={() => change(p.id, { active: !p.active })}>
                    {p.active ? t.settings.stop : t.settings.restore}
                  </button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {!fixed &&
        (adding ? (
          <form onSubmit={add}>
            <label>
              {t.settings.name}
              <input name="name" maxLength={100} required autoFocus />
            </label>
            <label>
              {t.cover.email}
              <input name="email" type="email" maxLength={200} required />
            </label>
            <label>
              {t.settings.role}
              <select name="role" defaultValue="analyst">
                {roles.map((r) => (
                  <option key={r} value={r}>
                    {t.roles[r].name}: {t.roles[r].about}
                  </option>
                ))}
              </select>
            </label>
            <div className="buttons">
              <button className="primary" disabled={busy}>
                {t.settings.addPerson}
              </button>
              <button type="button" onClick={() => setAdding(false)}>
                {t.common.cancel}
              </button>
            </div>
          </form>
        ) : (
          <button type="button" onClick={() => setAdding(true)}>
            {t.settings.addPerson}
          </button>
        ))}
    </Section>
  );
}

function Privacy() {
  const { busy, attempt, problem } = useAttempt();
  const [phone, setPhone] = useState("");
  const [found, setFound] = useState<Found | null>(null);
  const [sure, setSure] = useState(false);
  const [done, setDone] = useState("");

  const start = (value: string) => {
    setPhone(value);
    setFound(null);
    setSure(false);
    setDone("");
  };
  const find = (event: FormEvent) => {
    event.preventDefault();
    void attempt(async () => {
      setDone("");
      setFound(await post<Found>("/customers/find", { phone }));
    });
  };
  const erase = () =>
    attempt(async () => {
      const gone = await post<{ orders: number; payments: number; cases: number }>("/customers/forget", { phone });
      start("");
      setDone(t.settings.erased(count(gone.orders), count(gone.payments), count(gone.cases)));
    });
  const total = found ? found.orders.length + found.payments.length + found.cases.length : 0;

  return (
    <Section title={t.settings.privacy}>
      <p>{t.settings.privacyNote}</p>
      <form onSubmit={find}>
        <label>
          {t.settings.phone}
          <input value={phone} onChange={(e) => start(e.target.value)} inputMode="tel" autoComplete="off" maxLength={30} required />
        </label>
        <button disabled={busy}>{t.settings.find}</button>
      </form>
      {problem}
      <div aria-live="polite" className="stack">
        {done && <p className="good">{done}</p>}
        {found && total === 0 && <p>{t.settings.nothingHeld}</p>}
        {found && total > 0 && (
          <>
            <p>
              {t.settings.held(
                found.orders.length,
                count(found.orders.length),
                found.payments.length,
                count(found.payments.length),
                found.cases.length,
                count(found.cases.length),
              )}
            </p>
            <ul className="held">
              {[...found.orders, ...found.payments].slice(0, 20).map((r) => (
                <li key={r.ref}>
                  <span>{r.ref}</span>
                  <span className="quiet">{when(r.at)}</span>
                  <span className="num">{taka(r.amount)}</span>
                </li>
              ))}
            </ul>
            {sure ? (
              <div className="buttons">
                <strong>{t.settings.eraseSure}</strong>
                <button type="button" className="danger" disabled={busy} onClick={erase}>
                  {t.settings.eraseYes}
                </button>
                <button type="button" onClick={() => setSure(false)}>
                  {t.common.cancel}
                </button>
              </div>
            ) : (
              <button type="button" onClick={() => setSure(true)}>
                {t.settings.erase}
              </button>
            )}
          </>
        )}
      </div>
    </Section>
  );
}
