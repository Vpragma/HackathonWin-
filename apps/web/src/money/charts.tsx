import { useId, type ReactNode } from "react";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { categoryIcon, type CategoryKey } from "../format/category";
import { useNarrow } from "../components/useNarrow";
import { formatMoney } from "../format/money";
import { HATCHES, HatchDefs } from "../v7/MoneyPicture";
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
  hatch = false,
}: {
  rows: BarRow[];
  /** Слева — образец штриховки части, тот же, что в кольце и ленте. */
  hatch?: boolean;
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
      {rows.map((r, i) => {
        const width = Math.max(0.6, (Math.abs(kop(r.value)) / max) * 100);
        const mark = r.baseline ? (Math.abs(kop(r.baseline)) / max) * 100 : null;
        const body: ReactNode = (
          <>
            {hatch ? (
              <span className="h7 k7__swatch" data-hatch={i < HATCHES ? i : "rest"} aria-hidden="true" />
            ) : r.cat ? (
              <span className="icon-tile" data-cat={r.cat}>
                <Icon name={categoryIcon(r.cat)} size={18} />
              </span>
            ) : null}
            <span className="bars__main">
              <span className="bars__head">
                <BankText className="bars__label" value={r.label} />
                <span className="bars__value num">{r.valueText}</span>
              </span>
              <svg className="bars__track" width="100%" height="8" aria-hidden="true" focusable="false">
                <rect className="bars__rail" x="0" y="0" width="100%" height="8" rx="4" />
                <rect className="bars__fill" data-cat={r.cat} data-tone={r.tone} x="0" y="0" width={`${Math.max(2, width)}%`} height="8" rx="4" />
                {mark === null ? null : <rect className="bars__mark" x={`${Math.min(99.2, mark)}%`} y="0" width="2" height="8" />}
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

const PAD = { top: 26, right: 4, bottom: 30, left: 4 };

/**
 * Столбцы по месяцам: доход и расход рядом (12.15: «серая ломаная без подписей — непонятно, что это»), над столбцом — его
 * сумма, снизу — месяц. Размер рисунка — под ширину экрана, чтобы подписи не мельчали.
 */
export function MonthColumns({ columns, selected, onSelect, label, lineLabel }: { columns: Column[]; selected?: string | null; onSelect?: (key: string) => void; label: string; lineLabel: string }) {
  const narrow = useNarrow();
  const id = useId().replace(/:/g, "");
  const W = narrow ? 326 : 456;
  const H = narrow ? 200 : 170;
  const max = Math.max(1, ...columns.map((c) => Math.max(kop(c.total), kop(c.line ?? "0"))));
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;
  const step = innerW / Math.max(1, columns.length);
  const gap = narrow ? 4 : 12;
  const barW = Math.min(narrow ? 22 : 34, step * 0.36);
  const y = (v: number) => PAD.top + innerH - (v / max) * innerH;
  const roomy = !narrow && step >= 100; // сумма над каждым столбцом — когда помещается
  const top = { income: Math.max(0, ...columns.map((c) => kop(c.line ?? "0"))), expenses: Math.max(0, ...columns.map((c) => kop(c.total))) };
  const bar = (key: string, x: number, value: number, kind: "income" | "expenses", text: string | undefined, last: boolean) => {
    const figures = roomy || (!narrow && step >= 60 && (last || value === top[kind])); // тесно — только последний месяц и самый высокий столбец
    const h = Math.max(value > 0 ? 3 : 0, (value / max) * innerH);
    if (h <= 0) return null;
    return (
      <g key={key}>
        <rect className={kind === "income" ? "columns__in" : "columns__seg"} style={{ fill: kind === "income" ? "currentColor" : `url(#${id}-1)` }} x={x} y={PAD.top + innerH - h} width={barW} height={h} rx={Math.min(4, h / 2)} />
        {figures && text ? (
          <text className="columns__sum" x={x + barW / 2} y={PAD.top + innerH - h - 8} textAnchor="middle">
            {text}
          </text>
        ) : null}
      </g>
    );
  };
  return (
    <div className="columns">
      <svg className="columns__svg" viewBox={`0 0 ${W} ${H}`} role="group" aria-label={label}>
        <HatchDefs id={id} />
        <line className="columns__grid" x1={PAD.left} x2={W - PAD.right} y1={y(0)} y2={y(0)} />
        {columns.map((c, i) => {
          const mid = PAD.left + step * i + step / 2;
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
              {c.line ? bar("in", mid - gap / 2 - barW, kop(c.line), "income", whole(c.line), i === columns.length - 1) : null}
              {c.segments.map((s) => bar(s.key, c.line ? mid + gap / 2 : mid - barW / 2, kop(s.value), "expenses", whole(s.value), i === columns.length - 1))}
              <text className="columns__label" x={mid} y={H - 8} textAnchor="middle">
                {c.label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

/** Сумма над столбцом — без копеек и валюты: точная сумма есть в таблице и в подписи для чтения с экрана. */
function whole(amount: string): string {
  return formatMoney(amount).replace(/,\d{2}$/, "");
}

/** Легенда графика: цвет — слово. */
export function Legend({ items }: { items: { key: string; label: string; line?: boolean }[] }) {
  return (
    <ul className="legend">
      {items.map((it) => (
        <li key={it.key} className="legend__item">
          <span className="legend__swatch" data-kind={it.line ? "income" : "expenses"} aria-hidden="true" />
          {it.label}
        </li>
      ))}
    </ul>
  );
}
