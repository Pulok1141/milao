import { type FormEvent, useState } from "react";
import { type ApiError, type Setup, type User, get, post } from "./api.ts";
import { LanguageChoice, ThemeChoice } from "./App.tsx";
import { t } from "./i18n/index.ts";
import { Mark } from "./logo.tsx";
import { Problem } from "./parts.tsx";

interface Entry {
  email: string;
  password: string;
}

export function Cover({ setup, onDone }: { setup: Setup; onDone: (user: User) => void }) {
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [typing, setTyping] = useState(!setup.demo);
  /** The email and password were right, and the account also wants a one-time code. */
  const [waiting, setWaiting] = useState<Entry | null>(null);

  async function enter(entry: Entry, code = "") {
    setBusy(true);
    setError(null);
    try {
      const { needs_code } = await post<{ needs_code: boolean }>("/sign-in", { ...entry, code });
      if (needs_code) setWaiting(entry);
      else return onDone(await get<User>("/me"));
    } catch (problem) {
      setError(problem as ApiError);
    }
    setBusy(false);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (waiting) void enter(waiting, String(form.get("code")));
    else void enter({ email: String(form.get("email")), password: String(form.get("password")) });
  }

  return (
    <main className="cover">
      <div className="cover-title">
        <Mark size={132} moving />
        <h1 lang="bn">মিলাও</h1>
        <p>{t.cover.tagline}</p>
        <p className="credit">{t.cover.credit}</p>
      </div>
      <div className="cover-form">
        <div className="choices">
          <LanguageChoice />
          <ThemeChoice />
        </div>
        {error && <Problem error={error} />}
        {waiting ? (
          <form onSubmit={submit} key="code">
            <h2>{t.cover.codeTitle}</h2>
            <p>{t.cover.codeAbout}</p>
            <label>
              {t.cover.code}
              <input name="code" autoComplete="one-time-code" autoFocus required />
            </label>
            <div className="buttons">
              <button className="primary" disabled={busy}>
                {t.cover.signIn}
              </button>
              <button type="button" onClick={() => (setWaiting(null), setError(null))}>
                {t.cover.back}
              </button>
            </div>
          </form>
        ) : !typing ? (
          <>
            <h2>{t.cover.demoTitle}</h2>
            <p>{t.cover.demoAbout}</p>
            <ul className="people">
              {setup.demo_accounts.map((person) => (
                <li key={person.email}>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => enter({ email: person.email, password: setup.demo_password })}
                  >
                    <strong>{t.cover.enterAs(person.name)}</strong>
                    <span>{t.roles[person.role].about}</span>
                  </button>
                </li>
              ))}
            </ul>
            <p>
              <button type="button" className="link" onClick={() => (setTyping(true), setError(null))}>
                {t.cover.withPassword}
              </button>
            </p>
          </>
        ) : (
          <form onSubmit={submit} key="password">
            <h2>{t.cover.signIn}</h2>
            <label>
              {t.cover.email}
              <input name="email" type="email" autoComplete="username" required />
            </label>
            <label>
              {t.cover.password}
              <input name="password" type="password" autoComplete="current-password" required />
            </label>
            <div className="buttons">
              <button className="primary" disabled={busy}>
                {t.cover.signIn}
              </button>
              {setup.demo && (
                <button type="button" onClick={() => (setTyping(false), setError(null))}>
                  {t.cover.back}
                </button>
              )}
            </div>
          </form>
        )}
      </div>
    </main>
  );
}
