import { type KeyboardEvent, type PointerEvent, type ReactNode, useId, useLayoutEffect, useRef, useState } from "react";
import { t } from "./i18n/index.ts";
import { Scroll } from "./parts.tsx";
import { ticks } from "./scale.ts";

/** The width the page really gives the chart, so text is never stretched or shrunk. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box) return;
    const watch = new ResizeObserver(([entry]) => setWidth(Math.floor(entry!.contentRect.width)));
    watch.observe(box);
    return () => watch.disconnect();
  }, []);
  return [ref, width] as const;
}

/** A chart with a title, a line of explanation, and a table holding the same numbers. */
export function Figure({
  title,
  note,
  legend,
  table,
  children,
}: {
  title: string;
  note?: ReactNode;
  legend?: ReactNode;
  table: ReactNode;
  children: ReactNode;
}) {
  const [asTable, setAsTable] = useState(false);
  const id = useId();
  return (
    <section className="figure panel" aria-labelledby={id}>
      <header>
        <h2 id={id}>{title}</h2>
        <button type="button" className="link" onClick={() => setAsTable(!asTable)}>
          {asTable ? t.common.chart : t.common.table}
        </button>
      </header>
      {note && <p className="quiet">{note}</p>}
      {asTable ? (
        <Scroll label={title}>{table}</Scroll>
      ) : (
        <>
          {legend}
          {children}
        </>
      )}
    </section>
  );
}

export interface Column {
  key: string;
  label: string;
  value: number;
  marked?: boolean;
  tip: ReactNode;
}

const HEIGHT = 210;
const TOP = 22;
const BOTTOM = 26;

export function Columns({
  data,
  label,
  axis,
  every = 1,
  capped,
}: {
  data: Column[];
  label: string;
  axis: (value: number) => string;
  every?: number;
  /** Print the value on top of each column, or of the tallest alone when they would collide. */
  capped?: (column: Column) => string;
}) {
  const [box, width] = useWidth();
  const [at, setAt] = useState<number | null>(null);
  const steps = ticks(Math.max(...data.map((d) => d.value)), 3);
  const top = steps.at(-1) || 1;
  const left = Math.max(...steps.map((s) => axis(s).length)) * 7.4 + 10;
  const inner = Math.max(0, width - left);
  const slot = inner / data.length;
  const thick = Math.min(24, Math.max(3, slot - 3));
  const y = (value: number) => TOP + (HEIGHT - TOP - BOTTOM) * (1 - value / top);
  const base = y(0);

  const point = (event: PointerEvent<SVGSVGElement>) => {
    const x = event.clientX - event.currentTarget.getBoundingClientRect().left - left;
    setAt(x < 0 ? null : Math.min(data.length - 1, Math.floor(x / slot)));
  };
  const step = (event: KeyboardEvent) => {
    const by = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!by) return;
    event.preventDefault();
    setAt((now) => Math.min(data.length - 1, Math.max(0, (now ?? (by > 0 ? -1 : data.length)) + by)));
  };
  const caps = capped ? data.map(capped) : [];
  const roomy = Math.max(...caps.map((text) => text.length)) * 7.5 < slot;
  const tallest = data.reduce((best, d, i) => (d.value > data[best]!.value ? i : best), 0);
  const chosen = at === null ? undefined : data[at];

  return (
    <div className="plot" ref={box}>
      {width > 0 && (
        <svg
          width={width}
          height={HEIGHT}
          role="img"
          aria-label={label}
          tabIndex={0}
          onPointerMove={point}
          onPointerDown={point}
          onPointerLeave={() => setAt(null)}
          onKeyDown={step}
          onBlur={() => setAt(null)}
        >
          {steps.map((value) => (
            <g key={value}>
              <line className={value ? "grid" : "base"} x1={left} x2={width} y1={y(value)} y2={y(value)} />
              <text className="tick" x={left - 8} y={y(value) + 4} textAnchor="end">
                {axis(value)}
              </text>
            </g>
          ))}
          {data.map((d, i) => {
            const x = left + slot * i + (slot - thick) / 2;
            const tall = base - y(d.value);
            return (
              <g key={d.key}>
                {d.value > 0 && (
                  <path
                    className={`column${d.marked ? " marked" : ""}${at === i ? " here" : ""}`}
                    style={{ animationDelay: `${Math.min(i * 14, 420)}ms`, transformOrigin: `0 ${base}px` }}
                    d={roundedTop(x, base, thick, Math.max(tall, 1.5))}
                  />
                )}
                {capped && d.value > 0 && (roomy || i === tallest) && (
                  <text className="cap" x={x + thick / 2} y={base - tall - 7} textAnchor="middle">
                    {caps[i]}
                  </text>
                )}
                {(data.length - 1 - i) % every === 0 && (
                  <text
                    className="tick"
                    x={i && every > 1 && i === data.length - 1 ? width : x + thick / 2}
                    y={HEIGHT - 6}
                    textAnchor={i && every > 1 && i === data.length - 1 ? "end" : "middle"}
                  >
                    {d.label}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      )}
      {chosen && <Tip at={left + slot * (at! + 0.5)} width={width}>{chosen.tip}</Tip>}
    </div>
  );
}

function roundedTop(x: number, base: number, wide: number, tall: number): string {
  const r = Math.min(4, wide / 2, tall);
  return `M${x} ${base}V${base - tall + r}q0 ${-r} ${r} ${-r}h${wide - 2 * r}q${r} 0 ${r} ${r}V${base}z`;
}

function Tip({ at, width, children }: { at: number; width: number; children: ReactNode }) {
  const side = at > width / 2 ? "tip before" : "tip";
  return (
    <div className={side} style={{ left: at }} role="status">
      {children}
    </div>
  );
}

export interface Point {
  x: number;
  y: number;
}

/** One line, with a dot where Milao is set. */
export function Line({
  data,
  chosen,
  label,
  xAxis,
  yAxis,
  xLabel,
  mark,
  tip,
}: {
  data: Point[];
  chosen: Point;
  label: string;
  xAxis: (x: number) => string;
  yAxis: (y: number) => string;
  xLabel: string;
  mark: string;
  tip: (point: Point) => ReactNode;
}) {
  const [box, width] = useWidth();
  const [at, setAt] = useState<number | null>(null);
  const high = 240;
  const low = high - 44;
  const steps = ticks(Math.max(...data.map((d) => d.y)), 3);
  const left = Math.max(...steps.map((s) => yAxis(s).length)) * 7.4 + 10;
  const right = width - 14;
  const from = Math.min(...data.map((d) => d.x));
  const px = (x: number) => left + ((x - from) / (1 - from)) * (right - left);
  const py = (y: number) => 20 + (low - 20) * (1 - y / (steps.at(-1) || 1));
  const nearest = (x: number) =>
    data.reduce((best, d, i) => (Math.abs(px(d.x) - x) < Math.abs(px(data[best]!.x) - x) ? i : best), 0);
  const seen = at === null ? undefined : data[at];
  const xs = Array.from({ length: 5 }, (_, i) => from + ((1 - from) * i) / 4);

  return (
    <div className="plot" ref={box}>
      {width > 0 && (
        <svg
          width={width}
          height={high}
          role="img"
          aria-label={label}
          tabIndex={0}
          onPointerMove={(e) => setAt(nearest(e.clientX - e.currentTarget.getBoundingClientRect().left))}
          onPointerDown={(e) => setAt(nearest(e.clientX - e.currentTarget.getBoundingClientRect().left))}
          onPointerLeave={() => setAt(null)}
          onBlur={() => setAt(null)}
          onKeyDown={(e) => {
            const by = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
            if (!by) return;
            e.preventDefault();
            setAt((now) => Math.min(data.length - 1, Math.max(0, (now ?? nearest(px(chosen.x))) + by)));
          }}
        >
          {steps.map((value) => (
            <g key={value}>
              <line className={value ? "grid" : "base"} x1={left} x2={right} y1={py(value)} y2={py(value)} />
              <text className="tick" x={left - 8} y={py(value) + 4} textAnchor="end">
                {yAxis(value)}
              </text>
            </g>
          ))}
          {xs.map((x, i) => (
            <text key={x} className="tick" x={px(x)} y={low + 18} textAnchor={i === 0 ? "start" : i === 4 ? "end" : "middle"}>
              {xAxis(x)}
            </text>
          ))}
          <text className="tick" x={(left + right) / 2} y={high - 4} textAnchor="middle">
            {xLabel}
          </text>
          {seen && <line className="cross" x1={px(seen.x)} x2={px(seen.x)} y1={20} y2={low} />}
          <path className="trace" pathLength={1} d={`M${data.map((d) => `${px(d.x)} ${py(d.y)}`).join("L")}`} />
          <circle className="dot" cx={px(chosen.x)} cy={py(chosen.y)} r={5.5} />
          <text className="cap" x={px(chosen.x) - 10} y={py(chosen.y) - 12} textAnchor="end">
            {mark}
          </text>
          {seen && <circle className="dot seen" cx={px(seen.x)} cy={py(seen.y)} r={4.5} />}
        </svg>
      )}
      {seen && <Tip at={px(seen.x)} width={width}>{tip(seen)}</Tip>}
    </div>
  );
}
