import { useState } from "react";
import { at } from "./text";
import { num } from "./ui";

export interface Column {
  key: string;
  label: string;
  /** Подпись для чтения с экрана и всплывающей строки. */
  full: string;
  a: number;
  b: number;
}

const H = 160;
const GAP = 4;

/**
 * Столбцы «запросы, из них с документом» (один тон на ряд, второй — та же краска плотнее). Ширина — по экрану,
 * высота — числом; встроенных стилей нет (правило CSP). Под курсором и по нажатию — число словами.
 */
export function Columns({ rows, every = 1 }: { rows: Column[]; every?: number }) {
  const [active, setActive] = useState<string | null>(null);
  const top = Math.max(1, ...rows.map((r) => r.a));
  const step = 100 / rows.length;
  const picked = rows.find((r) => r.key === active) ?? null;
  return (
    <div className="adm-chart">
      <p className="adm-chart__read" aria-live="polite">
        {picked ? (
          <>
            <span>{picked.full}</span>
            <b className="num">{num(picked.a)}</b>
            <span>{at("overview.legend_turns")}</span>
            <b className="num">{num(picked.b)}</b>
            <span>{at("overview.legend_prepared")}</span>
          </>
        ) : (
          <>
            <span className="adm-chart__key" data-series="a">
              {at("overview.legend_turns")}
            </span>
            <span className="adm-chart__key" data-series="b">
              {at("overview.legend_prepared")}
            </span>
          </>
        )}
      </p>
      <div className="adm-chart__plot">
        <svg className="adm-chart__svg" width="100%" height={H} role="img" aria-label={rows.map((r) => `${r.full}: ${r.a}`).join("; ")}>
          {[0.5, 1].map((share) => (
            <line key={share} className="adm-chart__grid" x1="0" x2="100%" y1={H - share * (H - 12)} y2={H - share * (H - 12)} />
          ))}
          {rows.map((r, i) => {
            const a = Math.round((r.a / top) * (H - 12));
            const b = Math.round((r.b / top) * (H - 12));
            const x = `${i * step + GAP / 14}%`;
            const w = `${Math.max(0.6, step - GAP / 7)}%`;
            return (
              <g key={r.key}>
                <rect className="adm-chart__bar" data-active={active === r.key ? "true" : undefined} x={x} y={H - Math.max(a, r.a ? 3 : 0)} width={w} height={Math.max(a, r.a ? 3 : 0)} rx="3" />
                <rect className="adm-chart__bar adm-chart__bar--b" x={x} y={H - Math.max(b, r.b ? 3 : 0)} width={w} height={Math.max(b, r.b ? 3 : 0)} rx="3" />
                <rect
                  className="adm-chart__hit"
                  x={`${i * step}%`}
                  y="0"
                  width={`${step}%`}
                  height={H}
                  onMouseEnter={() => setActive(r.key)}
                  onMouseLeave={() => setActive(null)}
                  onClick={() => setActive(active === r.key ? null : r.key)}
                />
              </g>
            );
          })}
        </svg>
        <ol className="adm-chart__axis" aria-hidden="true" data-count={rows.length}>
          {rows.map((r, i) => (
            <li key={r.key}>{i % every === 0 ? r.label : ""}</li>
          ))}
        </ol>
      </div>
    </div>
  );
}

/** Простые столбцы одной величины: расход по дням. */
export function Bars({ rows }: { rows: { key: string; label: string; value: number; text: string }[] }) {
  const top = Math.max(0.0001, ...rows.map((r) => r.value));
  return (
    <ul className="adm-bars">
      {rows.map((r) => (
        <li key={r.key}>
          <span className="adm-bars__label">{r.label}</span>
          <svg className="adm-bars__track" width="100%" height="8" aria-hidden="true">
            <rect className="adm-bars__rail" x="0" y="0" width="100%" height="8" rx="4" />
            <rect className="adm-bars__fill" x="0" y="0" width={`${Math.max(r.value ? 1.5 : 0, (r.value / top) * 100)}%`} height="8" rx="4" />
          </svg>
          <span className="adm-bars__value num">{r.text}</span>
        </li>
      ))}
    </ul>
  );
}
