import { useCallback, useEffect, useRef, useState } from "react";
import { type Role, type Setup, type User, get, post, whenSignedOut } from "./api.ts";
import { Ask } from "./Ask.tsx";
import { Cover } from "./Cover.tsx";
import { useApi, useChoices, useLocation } from "./hooks.ts";
import { LANGS, WORDS, lang, setLang, setTheme, t, theme } from "./i18n/index.ts";
import { Icon, type IconName } from "./icons.tsx";
import { Loading, Mark } from "./logo.tsx";
import { Accuracy } from "./pages/Accuracy.tsx";
import { Books } from "./pages/Books.tsx";
import { Cases } from "./pages/Cases.tsx";
import { Files } from "./pages/Files.tsx";
import { History } from "./pages/History.tsx";
import { Report } from "./pages/Report.tsx";
import { OwnPassword, Settings } from "./pages/Settings.tsx";
import { Today } from "./pages/Today.tsx";
import { Choice, Link, Problem } from "./parts.tsx";

type PageName = "today" | "cases" | "books" | "report" | "files" | "accuracy" | "history" | "settings";
const PAGES: PageName[] = ["today", "cases", "books", "report", "files", "accuracy", "history", "settings"];
/** On a phone these sit in the bar at the bottom, and the rest are under "More". */
const ON_PHONE: PageName[] = ["today", "cases", "report"];
const pathOf = (page: PageName) => (page === "today" ? "/" : `/${page}`);

export interface Session {
  user: User;
  setup: Setup;
  canEdit: boolean;
  /** At least this role? */
  is: (role: Role) => boolean;
  setUser: (user: User) => void;
}

export function App() {
  useChoices();
  const setup = useApi<Setup>("/setup");
  const [user, setUser] = useState<User | null>(null);
  const [checking, setChecking] = useState(true);
  const [asking, setAsking] = useState(false);
  const { pathname } = useLocation();
  const more = useRef<HTMLDialogElement>(null);
  const main = useRef<HTMLElement>(null);
  const page = PAGES.find((name) => name !== "today" && pathname.startsWith(pathOf(name))) ?? "today";

  const leave = useCallback(() => {
    setAsking(false);
    setUser(null);
  }, []);

  useEffect(() => {
    whenSignedOut(leave);
    get<User>("/me")
      .then(setUser, () => {})
      .finally(() => setChecking(false));
  }, [leave]);

  useEffect(() => {
    scrollTo(0, 0);
  }, [page]);
  useEffect(() => {
    document.title = user ? `${t.pages[page]} · Milao` : "Milao";
  });

  if (setup.error)
    return (
      <main className="alone">
        <Problem error={setup.error} />
      </main>
    );
  if (!setup.data || checking) return <Loading label={t.common.loading} />;
  if (!user) return <Cover setup={setup.data} onDone={setUser} />;
  if (user.must_change) return <OwnPassword user={user} onDone={setUser} />;

  const { roles } = setup.data;
  const is = (role: Role) => roles.indexOf(user.role) >= roles.indexOf(role);
  const session: Session = { user, setup: setup.data, canEdit: is("analyst"), is, setUser };
  const signOut = () => post("/sign-out").catch(() => {}).then(leave);
  const nav = (name: PageName) => (
    <li key={name}>
      <Link
        href={pathOf(name)}
        aria-current={name === page ? "page" : undefined}
        onClick={() => more.current?.close()}
      >
        <Icon name={name} />
        <span>{t.pages[name]}</span>
      </Link>
    </li>
  );
  const choices = (
    <div className="choices">
      <LanguageChoice />
      <ThemeChoice />
    </div>
  );
  const who = (
    <div className="who">
      <strong>{user.name}</strong>
      <span>{t.roles[user.role].name}</span>
      <button type="button" onClick={signOut}>
        {setup.data.demo ? t.common.switchPerson : t.common.signOut}
      </button>
    </div>
  );

  return (
    <div className={asking ? "book asking" : "book"}>
      <a className="skip" href="#page" onClick={(e) => (e.preventDefault(), main.current?.focus())}>
        {t.common.goToContent}
      </a>
      <nav className="spine" aria-label={t.common.mainMenu}>
        <Link href="/" className="brand" aria-label={`Milao, ${t.pages.today}`}>
          <Mark size={38} />
          <span lang="bn">মিলাও</span>
        </Link>
        <ul>{PAGES.map(nav)}</ul>
        <button type="button" className="ask-button" aria-expanded={asking} onClick={() => setAsking(!asking)}>
          <Icon name="ask" />
          {t.ask.button}
        </button>
        <div className="spine-foot">
          {who}
          {choices}
        </div>
      </nav>

      <main className="page" id="page" key={page} ref={main} tabIndex={-1}>
        {page === "today" && <Today session={session} />}
        {page === "cases" && <Cases session={session} />}
        {page === "books" && <Books session={session} />}
        {page === "report" && <Report session={session} />}
        {page === "files" && <Files session={session} />}
        {page === "accuracy" && <Accuracy />}
        {page === "history" && <History session={session} />}
        {page === "settings" && <Settings session={session} />}
      </main>

      {asking && <Ask onClose={() => setAsking(false)} />}

      <nav className="dock" aria-label={t.common.mainMenu}>
        <ul>
          {ON_PHONE.map(nav)}
          <li>
            <button type="button" aria-expanded={asking} onClick={() => setAsking(!asking)}>
              <Icon name="ask" />
              <span>{t.ask.tab}</span>
            </button>
          </li>
          <li>
            <button
              type="button"
              aria-current={ON_PHONE.includes(page) ? undefined : "page"}
              onClick={() => more.current?.showModal()}
            >
              <Icon name="more" />
              <span>{t.pages.more}</span>
            </button>
          </li>
        </ul>
      </nav>
      <dialog className="sheet" ref={more} aria-label={t.pages.more} onClick={(e) => e.target === more.current && more.current.close()}>
        <div>
          <ul>{PAGES.filter((name) => !ON_PHONE.includes(name)).map(nav)}</ul>
          {choices}
          {who}
          <button type="button" onClick={() => more.current?.close()}>
            {t.common.close}
          </button>
        </div>
      </dialog>
    </div>
  );
}

export function LanguageChoice() {
  return (
    <Choice
      label={t.settings.language}
      value={lang}
      onChange={setLang}
      options={LANGS.map((l) => [l, <span lang={l}>{WORDS[l].language}</span>] as const)}
    />
  );
}

export function ThemeChoice({ full = false }: { full?: boolean }) {
  const names = t.settings.themes;
  return (
    <Choice
      label={t.settings.colours}
      value={theme}
      onChange={setTheme}
      options={[
        ["light", full ? names.light : <Icon name={"sun" satisfies IconName} />, names.light],
        ["dark", full ? names.dark : <Icon name="moon" />, names.dark],
        ["system", full ? names.system : <Icon name="auto" />, names.system],
      ]}
    />
  );
}
