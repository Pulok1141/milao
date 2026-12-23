import { type FormEvent, useEffect, useRef, useState } from "react";
import { type Answer, type ApiError, post } from "./api.ts";
import { count, taka } from "./format.ts";
import { lang, t } from "./i18n/index.ts";
import { Icon } from "./icons.tsx";
import { Mark } from "./logo.tsx";
import { Link, Problem } from "./parts.tsx";

interface Turn {
  id: number;
  question: string;
  answer?: Answer;
  error?: ApiError;
}

export function Ask({ onClose }: { onClose: () => void }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const busy = turns.some((turn) => !turn.answer && !turn.error);

  useEffect(() => {
    input.current?.focus();
  }, []);
  useEffect(() => {
    // In braces: new browsers return a promise here, and an effect must not.
    end.current?.scrollIntoView({ block: "end" });
  }, [turns]);

  /** On a phone the panel covers the page, so following a link puts it away. */
  const follow = () => {
    if (matchMedia("(max-width: 52rem)").matches) onClose();
  };

  async function ask(question: string) {
    if (!question.trim() || busy) return;
    const id = Date.now();
    setText("");
    setTurns((all) => [...all, { id, question }]);
    const finish = (part: Partial<Turn>) =>
      setTurns((all) => all.map((turn) => (turn.id === id ? { ...turn, ...part } : turn)));
    try {
      finish({ answer: await post<Answer>("/ask", { question, lang }) });
    } catch (problem) {
      finish({ error: problem as ApiError });
    }
  }

  return (
    <aside className="ask" aria-label={t.ask.title} onKeyDown={(e) => e.key === "Escape" && onClose()}>
      <header>
        <Mark size={30} />
        <h2>{t.ask.title}</h2>
        <button type="button" className="plain" aria-label={t.common.close} onClick={onClose}>
          <Icon name="close" />
        </button>
      </header>
      <div className="talk" aria-live="polite">
        <p className="quiet">{t.ask.hello}</p>
        {turns.length === 0 && (
          <ul className="try">
            {t.ask.try.map((question) => (
              <li key={question}>
                <button type="button" onClick={() => ask(question)}>
                  {question}
                </button>
              </li>
            ))}
          </ul>
        )}
        {turns.map(({ id, question, answer, error }) => (
          <div key={id} className="turn">
            <p className="asked">
              <span className="hidden">{t.ask.you}: </span>
              {question}
            </p>
            {error && <Problem error={error} />}
            {!answer && !error && (
              <p className="thinking" role="status">
                <Mark size={26} moving />
                {t.ask.thinking}
              </p>
            )}
            {answer && (
              <div className="answer">
                <p>{answer.text}</p>
                {answer.rows.length > 0 && (
                  <ul>
                    {answer.rows.map((row, i) => (
                      <li key={i}>
                        {row.href ? <Link href={row.href} onClick={follow}>
                            {row.name}
                          </Link> : <span>{row.name}</span>}
                        <span className="num">
                          {row.amount !== null ? taka(row.amount) : row.count !== null && t.ask.cases(row.count, count(row.count))}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                {answer.href && answer.rows.every((row) => !row.href) && (
                  <p>
                    <Link href={answer.href} onClick={follow}>{t.ask.open}</Link>
                  </p>
                )}
                <p className="quiet by">{answer.by === "claude" ? t.ask.byClaude : t.ask.byMilao}</p>
              </div>
            )}
          </div>
        ))}
        <div ref={end} />
      </div>
      <form
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          void ask(text);
        }}
      >
        <input
          ref={input}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={t.ask.placeholder}
          aria-label={t.ask.placeholder}
          maxLength={300}
        />
        <button className="primary" aria-label={t.ask.send} disabled={busy || !text.trim()}>
          <Icon name="send" />
        </button>
      </form>
    </aside>
  );
}
