import { type ChangeEvent, useState } from "react";
import type { Session } from "../App.tsx";
import { ApiError, download, post, upload } from "../api.ts";
import { count } from "../format.ts";
import { navigate } from "../hooks.ts";
import { t } from "../i18n/index.ts";
import { Page, Problem } from "../parts.tsx";

const KINDS = ["orders", "payments", "settlements", "deposits"] as const;

interface Imported {
  added: number;
  updated: number;
  unchanged: number;
}

export function Files({ session }: { session: Session }) {
  const [results, setResults] = useState<Record<string, Imported | ApiError>>({});
  const [busy, setBusy] = useState("");
  const [failed, setFailed] = useState<ApiError | null>(null);

  async function send(kind: string, event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const file = input.files?.[0];
    if (!file) return;
    setBusy(kind);
    let result: Imported | ApiError;
    try {
      result = await upload<Imported>(`/import/${kind}`, file);
    } catch (problem) {
      result = problem as ApiError;
    }
    input.value = "";
    setResults((all) => ({ ...all, [kind]: result }));
    setBusy("");
  }

  async function startOver() {
    setBusy("demo");
    setFailed(null);
    try {
      await post("/demo/reset");
      navigate("/");
    } catch (problem) {
      setFailed(problem as ApiError);
      setBusy("");
    }
  }

  return (
    <Page title={t.pages.files}>
      <p className="lead">{t.files.lead}</p>
      {!session.canEdit && <p className="quiet">{t.files.lookOnly}</p>}
      <ul className="files">
        {KINDS.map((kind) => {
          const result = results[kind];
          return (
            <li key={kind}>
              <div>
                <h2>{t.files.kinds[kind].name}</h2>
                <p>{t.files.kinds[kind].about}</p>
                <div aria-live="polite">
                  {result instanceof ApiError && <Problem error={result} />}
                  {result && !(result instanceof ApiError) && (
                    <p className="good">
                      {t.files.done(result.added, count(result.added), count(result.updated), count(result.unchanged))}
                    </p>
                  )}
                </div>
              </div>
              <div className="buttons">
                {session.canEdit && (
                  <label className="button">
                    {busy === kind ? t.files.adding : t.files.add}
                    <input type="file" accept=".csv,text/csv" disabled={busy !== ""} onChange={(e) => send(kind, e)} />
                  </label>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setFailed(null);
                    download(`/import/${kind}/sample.csv`, `${kind}.csv`).catch(setFailed);
                  }}
                >
                  {t.files.sample}
                </button>
              </div>
            </li>
          );
        })}
      </ul>
      {failed && <Problem error={failed} />}
      {session.setup.demo && session.canEdit && (
        <section className="start-over">
          <h2>{t.files.againTitle}</h2>
          <p>{t.files.againAbout}</p>
          <button type="button" disabled={busy !== ""} onClick={startOver}>
            {busy === "demo" ? t.files.starting : t.files.again}
          </button>
        </section>
      )}
    </Page>
  );
}
