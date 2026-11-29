import type { ReactNode } from "react";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { categoryIcon, categoryKey, type CategoryKey } from "../format/category";
import { kop } from "./num";

/**
 * Графики «Деньги под контролем» (docs/10, раздел 2.6; вид — docs/11). Числа считает банк; здесь только
 * рисование. Ширина и высота задаются атрибутами SVG, цвет — классами: встроенных стилей нет (правило CSP).
 * Каждый столбец — кнопка: нажатие открывает операции, из которых он сложен.
 */

export interface BarRow {
  key: string;
  label: string;
  /** Сумма строкой от банка — только для длины столбца. */
  value: string;
  valueText: string;
  /** Категория для значка и цвета; нет — нейтральный столбец. */
  cat?: CategoryKey;
  /** Подпись справа под суммой: доля или «+132 %». */
  note?: string;
  tone?: "neutral" | "up" | "down";
  /** С чем сравниваем («обычно»): тонкая отметка на шкале. */
  baseline?: string;
  baselineText?: string;
}

/** Горизонтальные столбцы: что больше, что меньше. */
export function BarList({
  rows,
  selected,
  onSelect,
  label,
  total,
}: {
  rows: BarRow[];
  selected?: string | null;
  onSelect?: (key: string) => void;
  label: string;
  /** Длина полосы — доля от этой суммы (все траты), а не от наибольшей строки: «66,2 %» — две трети дорожки. */
  total?: string;
}) {
  const biggest = Math.max(1, ...rows.map((r) => Math.max(Math.abs(kop(r.value)), Math.abs(kop(r.baseline ?? "0")))));
  const max = total ? Math.max(biggest, Math.abs(kop(total))) : biggest;
  return (
    <ul className="bars" aria-label={label}>
      {rows.map((r) => {
        const width = Math.max(0.6, (Math.abs(kop(r.value)) / max) * 100);
        const mark = r.baseline ? (Math.abs(kop(r.baseline)) / max) * 100 : null;
        const body: ReactNode = (
          <>
            {r.cat ? (
              <span className="icon-tile" data-cat={r.cat}>
                <Icon name={categoryIcon(r.cat)} size={18} />
              </span>
            ) : null}
            <span className="bars__main">
              <span className="bars__head">
                <BankText className="bars__label" value={r.label} />
                <span className="bars__value num">{r.valueText}</span>
              </span>
              <svg className="bars__track" viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true" focusable="false">
                <rect className="bars__rail" x="0" y="0" width="100" height="8" rx="4" />
                <rect className="bars__fill" data-cat={r.cat} data-tone={r.tone} x="0" y="0" width={width} height="8" rx="4" />
                {mark === null ? null : <rect className="bars__mark" x={Math.min(99.2, mark)} y="-1" width="0.8" height="10" />}
              </svg>
              {r.note || r.baselineText ? (
                <span className="bars__foot">
                  {r.baselineText ? <span className="bars__baseline num">{r.baselineText}</span> : <span />}
                  {r.note ? (
                    <span className="bars__note num" data-tone={r.tone}>
                      {r.note}
                    </span>
                  ) : null}
                </span>
              ) : null}
            </span>
          </>
        );
        return (
          <li key={r.key} className="bars__row" data-selected={selected === r.key ? "true" : undefined}>
            {onSelect ? (
              <button type="button" className="bars__button" aria-pressed={selected === r.key} onClick={() => onSelect(r.key)}>
                {body}
              </button>
            ) : (
              <div className="bars__button bars__button--static">{body}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export interface ColumnSegment {
  key: string;
  value: string;
}

export interface Column {
  key: string;
  label: string;
  /** Расходы месяца по категориям — снизу вверх. */
  segments: ColumnSegment[];
  total: string;
  totalText: string;
  /** Доход месяца — точка линии. */
  line?: string;
  lineText?: string;
}

const W = 560;
const H = 260;
const PAD = { top: 16, right: 8, bottom: 32, left: 8 };

/** Столбцы по месяцам с разбивкой по категориям и линией дохода. */
export function MonthColumns({ columns, selected, onSelect, label, lineLabel }: { columns: Column[]; selected?: string | null; onSelect?: (key: string) => void; label: string; lineLabel: string }) {
  const max = Math.max(1, ...columns.map((c) => Math.max(kop(c.total), kop(c.line ?? "0"))));
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;
  const step = innerW / Math.max(1, columns.length);
  const barW = Math.min(40, step * 0.58);
  const y = (v: number) => PAD.top + innerH - (v / max) * innerH;
  const points = columns.map((c, i) => `${(PAD.left + step * i + step / 2).toFixed(1)},${y(kop(c.line ?? "0")).toFixed(1)}`).join(" ");
  return (
    <div className="columns">
      <svg className="columns__svg" viewBox={`0 0 ${W} ${H}`} role="group" aria-label={label}>
        {[0.25, 0.5, 0.75, 1].map((g) => (
          <line key={g} className="columns__grid" x1={PAD.left} x2={W - PAD.right} y1={y(max * g)} y2={y(max * g)} />
        ))}
        {columns.map((c, i) => {
          const x = PAD.left + step * i + (step - barW) / 2;
          let acc = 0;
          return (
            <g
              key={c.key}
              className="columns__col"
              data-selected={selected === c.key ? "true" : undefined}
              role={onSelect ? "button" : undefined}
              tabIndex={onSelect ? 0 : undefined}
              aria-label={`${c.label}: ${c.totalText}${c.lineText ? `, ${lineLabel} ${c.lineText}` : ""}`}
              aria-pressed={onSelect ? selected === c.key : undefined}
              onClick={onSelect ? () => onSelect(c.key) : undefined}
              onKeyDown={
                onSelect
                  ? (e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelect(c.key);
                      }
                    }
                  : undefined
              }
            >
              <rect className="columns__hit" x={PAD.left + step * i} y={PAD.top} width={step} height={innerH + PAD.bottom} />
              {c.segments.map((s) => {
                const h = (kop(s.value) / max) * innerH;
                const top = y(acc + kop(s.value));
                acc += kop(s.value);
                return h > 0.4 ? <rect key={s.key} className="columns__seg" data-cat={categoryKey(s.key)} x={x} y={top} width={barW} height={h} /> : null;
              })}
              <text className="columns__label" x={PAD.left + step * i + step / 2} y={H - 10} textAnchor="middle">
                {c.label}
              </text>
            </g>
          );
        })}
        {columns.some((c) => c.line) ? (
          <>
            <polyline className="columns__line" points={points} />
            {columns.map((c, i) => (
              <circle key={c.key} className="columns__dot" cx={PAD.left + step * i + step / 2} cy={y(kop(c.line ?? "0"))} r="3.5" />
            ))}
          </>
        ) : null}
      </svg>
    </div>
  );
}

/** Легенда графика: цвет — слово. */
export function Legend({ items }: { items: { key: string; label: string; line?: boolean }[] }) {
  return (
    <ul className="legend">
      {items.map((it) => (
        <li key={it.key} className="legend__item">
          <span className={it.line ? "legend__line" : "legend__swatch"} data-cat={it.line ? undefined : categoryKey(it.key)} aria-hidden="true" />
          {it.label}
        </li>
      ))}
    </ul>
  );
}
