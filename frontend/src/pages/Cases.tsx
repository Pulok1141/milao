import { useEffect, useState } from "react";
import type { Session } from "../App.tsx";
import { type ApiError, type CaseList, type CaseRow, download } from "../api.ts";
import { count, onDay, taka } from "../format.ts";
import { navigate, useApi, useLocation } from "../hooks.ts";
import { t } from "../i18n/index.ts";
import { Link, Page, Problem } from "../parts.tsx";
import { CaseDetail } from "./CaseDetail.tsx";

const TABS = ["open", "pending", "closed"] as const;

export function Cases({ session }: { session: Session }) {
  const { pathname, searchParams } = useLocation();
  const id = Number(pathname.split("/")[2]) || null;
  const status = searchParams.get("status") ?? "open";
  const kind = searchParams.get("kind") ?? "";
  const provider = searchParams.get("provider") ?? "";
  const q = searchParams.get("q") ?? "";
  const page = Number(searchParams.get("page")) || 1;
  const query = new URLSearchParams({ status, kind, provider, q });
  const list = useApi<CaseList>(`/cases?${query}&page=${page}`);
  const [failed, setFailed] = useState<ApiError | null>(null);

  function link(changes: Record<string, string>, caseId = id): string {
    const next = new URLSearchParams(searchParams);
    if (!("page" in changes) && Object.keys(changes).length) next.delete("page");
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    const text = next.toString();
    return `/cases${caseId ? `/${caseId}` : ""}${text ? `?${text}` : ""}`;
  }

  const [typed, setTyped] = useState(q);
  useEffect(() => {
    if (typed === q) return;
    const timer = setTimeout(() => navigate(link({ q: typed }, null), true), 250);
    return () => clearTimeout(timer);
  });

  const data = list.data;
  const pages = data ? Math.ceil(data.total / data.page_size) : 0;
  return (
    <Page
      title={t.pages.cases}
      aside={
        <button
          type="button"
          onClick={() => {
            setFailed(null);
            download(`/cases/export.csv?${query}`, "milao-cases.csv").catch(setFailed);
          }}
        >
          {t.cases.download}
        </button>
      }
    >
      {failed && <Problem error={failed} />}
      <div className="filters">
        <div className="tabs" role="group" aria-label={t.cases.status}>
          {TABS.map((value) => (
            <Link
              key={value}
              href={link({ status: value === "open" ? "" : value }, null)}
              aria-current={status === value ? "true" : undefined}
            >
              {t.cases.tabs[value]}
            </Link>
          ))}
        </div>
        <select aria-label={t.common.problem} value={kind} onChange={(e) => navigate(link({ kind: e.target.value }, null))}>
          <option value="">{t.cases.allProblems}</option>
          {session.setup.kinds.map((k) => (
            <option key={k} value={k}>
              {t.kinds[k].name}
            </option>
          ))}
        </select>
        <select
          aria-label={t.common.provider}
          value={provider}
          onChange={(e) => navigate(link({ provider: e.target.value }, null))}
        >
          <option value="">{t.cases.allProviders}</option>
          {Object.entries(session.setup.providers).map(([code, name]) => (
            <option key={code} value={code}>
              {name}
            </option>
          ))}
        </select>
        <input
          type="search"
          aria-label={t.cases.search}
          placeholder={t.cases.placeholder}
          maxLength={100}
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
        />
      </div>

      {list.error && <Problem error={list.error} />}
      <div className={id ? "split has-case" : "split"}>
        <div className="case-list">
          {data && (
            <p className="quiet">
              {data.total ? t.cases.total(data.total, count(data.total), taka(data.amount)) : emptyText(status, kind, q)}
            </p>
          )}
          <ul>
            {data?.cases.map((c) => (
              <li key={c.id}>
                <Link href={link({}, c.id)} aria-current={c.id === id ? "true" : undefined}>
                  <span className="case-name">{t.kinds[c.kind].name}</span>
                  <span className="num">{taka(c.amount)}</span>
                  <span className="quiet">{c.subject}</span>
                  <span className="quiet end">{closing(c)}</span>
                </Link>
              </li>
            ))}
          </ul>
          {pages > 1 && (
            <nav className="pager" aria-label={t.cases.pagesOf}>
              {page > 1 ? <Link href={link({ page: String(page - 1) })}>{t.cases.previous}</Link> : <span />}
              <span className="quiet">{t.cases.page(count(page), count(pages))}</span>
              {page < pages ? <Link href={link({ page: String(page + 1) })}>{t.cases.next}</Link> : <span />}
            </nav>
          )}
        </div>
        <div className="case-detail">
          {id ? (
            <CaseDetail key={id} id={id} session={session} back={link({}, null)} onChange={list.reload} />
          ) : (
            data !== null && data.total > 0 && <p className="quiet hint">{t.cases.choose}</p>
          )}
        </div>
      </div>
    </Page>
  );
}

function closing(c: CaseRow): string {
  if (c.status === "open") return onDay(c.opened_at);
  if (!c.action || c.status === "recovered") return t.statuses[c.status];
  return c.status === "pending" ? t.actions[c.action].button : t.actions[c.action].done;
}

function emptyText(status: string, kind: string, q: string): string {
  if (q || kind) return t.cases.noMatch;
  if (status === "pending") return t.cases.nonePending;
  if (status === "closed") return t.cases.noneClosed;
  return t.cases.noneOpen;
}
