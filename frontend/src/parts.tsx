import { type AnchorHTMLAttributes, type ReactNode, useState } from "react";
import { type ApiError, type Verification, get } from "./api.ts";
import { count } from "./format.ts";
import { navigate } from "./hooks.ts";
import { t } from "./i18n/index.ts";
import { type Cell, align } from "./trx.ts";

export function Link({ href, onClick, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) {
  return (
    <a
      {...rest}
      href={href}
      onClick={(event) => {
        onClick?.(event);
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
        event.preventDefault();
        navigate(href);
      }}
    />
  );
}

export function Problem({ error }: { error: ApiError }) {
  return (
    <div className="problem" role="alert">
      <p>{error.message}</p>
      {error.rows.length > 0 && (
        <ul>
          {error.rows.map((row) => (
            <li key={row}>{row}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A wide table that slides sideways on a phone. It takes focus so that arrow keys work on it. */
export function Scroll({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="scroll" role="region" aria-label={label} tabIndex={0}>
      {children}
    </div>
  );
}

export function Page({ title, aside, children }: { title: ReactNode; aside?: ReactNode; children: ReactNode }) {
  return (
    <>
      <header className="page-head">
        <h1>{title}</h1>
        {aside}
      </header>
      {children}
    </>
  );
}

/** A choice between a few things, all of them visible. */
export function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: readonly (readonly [T, ReactNode, string?])[];
  onChange: (value: T) => void;
}) {
  return (
    <div className="choice" role="group" aria-label={label}>
      {options.map(([key, name, spoken]) => (
        <button key={key} type="button" aria-pressed={key === value} aria-label={spoken} title={spoken} onClick={() => onChange(key)}>
          {name}
        </button>
      ))}
    </div>
  );
}

export function CopyButton({ text }: { text: string }) {
  const [state, setState] = useState<"" | "copied" | "blocked">("");
  return (
    <>
      <button
        type="button"
        onClick={() =>
          navigator.clipboard.writeText(text).then(
            () => {
              setState("copied");
              setTimeout(() => setState(""), 2000);
            },
            () => setState("blocked"),
          )
        }
      >
        {state === "copied" ? t.common.copied : t.common.copy}
      </button>
      <span className="quiet" aria-live="polite">
        {state === "blocked" && t.common.copyFailed}
      </span>
    </>
  );
}

/** Asks the server to check every seal in the books or the history. */
export function useSealCheck(path: string) {
  const [check, setCheck] = useState<Verification | null>(null);
  const [failed, setFailed] = useState<ApiError | null>(null);
  const button = (
    <button
      type="button"
      className="primary"
      onClick={() => {
        setCheck(null);
        setFailed(null);
        get<Verification>(path).then(setCheck, setFailed);
      }}
    >
      {t.books.check}
    </button>
  );
  const result = (
    <div aria-live="polite">
      {failed && <Problem error={failed} />}
      {check && <p className={check.ok ? "good" : "problem"}>{sealText(check)}</p>}
    </div>
  );
  return { button, result };
}

function sealText(check: Verification): string {
  if (!check.ok) return t.seal.bad(count(check.broken_at ?? 0), t.seal.problems[check.problem ?? ""] ?? "");
  return check.entries ? t.seal.good(check.entries, count(check.entries)) : t.seal.empty;
}

/** Two TrxIDs, one above the other, with the characters that differ marked. */
export function TrxCompare({ typed, real }: { typed: string; real: string }) {
  const { top, bottom } = align(typed.toUpperCase(), real);
  const row = (cells: Cell[], label: string, value: string) => (
    <div className="trx-row">
      <span className="trx-label">{label}</span>
      <span className="trx-cells" role="img" aria-label={value || t.one.nothing}>
        {cells.map((cell, i) => (
          <span key={i} className={cell.same ? "trx-char" : "trx-char differs"} aria-hidden>
            {cell.char || "\u00a0"}
          </span>
        ))}
      </span>
    </div>
  );
  return (
    <div className="trx">
      {row(top, t.one.typed, typed)}
      {row(bottom, t.one.real, real)}
    </div>
  );
}

/** What an account in the books is called. */
export function accountName(code: string, providers: Record<string, string>): string {
  const [head = "", provider = ""] = code.split(":");
  const name = providers[provider] ?? provider;
  if (head === "owed") return t.owedBy(name);
  if (head === "claims") return t.claimedFrom(name);
  return t.accounts[code] ?? code;
}

