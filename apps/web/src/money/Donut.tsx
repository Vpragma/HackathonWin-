import type { SpendingReport } from "../contracts/bank_money";
import { Icon } from "../components/Icon";
import { categoryIcon, categoryKey, categoryLabel } from "../format/category";
import { formatMoney } from "../format/money";
import { HeroMoney } from "../home/Widgets";
import { t } from "../texts";

const R = 70;
const STROKE = 26;
const C = 2 * Math.PI * R;
const GAP = 2.5; // просвет между дугами, px по окружности

/**
 * Кольцо трат по категориям (docs/12, раздел 2, по образцу T-Bank): дуги — доли, которые посчитал банк
 * (share_percent), в центре — сумма периода; под кольцом — категории «таблетками» со значком и суммой.
 * Интерфейс ничего не складывает: длина дуги — только рисунок из доли банка.
 */
export function SpendingDonut({ report, selected, onSelect }: { report: SpendingReport; selected?: string | null; onSelect?: (key: string) => void }) {
  const currency = report.currency ?? "BYN";
  const groups = (report.groups ?? []).filter((g) => Number(g.share_percent) > 0);
  let offset = 0;
  const arcs = groups.map((g) => {
    const len = Math.max(0, (Number(g.share_percent) / 100) * C - (groups.length > 1 ? GAP : 0));
    const arc = { key: g.key, cat: categoryKey(g.key), len, offset };
    offset += (Number(g.share_percent) / 100) * C;
    return arc;
  });
  const label = groups.map((g) => `${categoryLabel(categoryKey(g.key))}: ${formatMoney(g.amount, currency)}, ${g.share_percent} %`).join("; ");
  return (
    <div className="donut">
      {/* донор (docs/17): крупное число над кольцом, под ним — что это; кольцо со свечением */}
      <div className="donut__head">
        <HeroMoney amount={report.total} currency={currency} className="donut__total" />
        <span className="donut__caption">{t("money.analytics.total")}</span>
      </div>
      <div className="donut__ring">
        <svg viewBox="0 0 200 200" className="donut__svg" role="img" aria-label={label || t("money.analytics.empty")}>
          <defs>
            <filter id="donut-glow" x="-40%" y="-40%" width="180%" height="180%">
              <feGaussianBlur stdDeviation="7" />
            </filter>
          </defs>
          <circle cx="100" cy="100" r={R} className="donut__track" strokeWidth={STROKE} fill="none" />
          <g className="donut__glow" filter="url(#donut-glow)">
            {arcs.map((a) => (
              <circle key={a.key} cx="100" cy="100" r={R} fill="none" strokeWidth={STROKE} className="donut__arc" data-cat={a.cat}
                strokeDasharray={`${a.len} ${C - a.len}`} strokeDashoffset={-a.offset} transform="rotate(-90 100 100)" />
            ))}
          </g>
          {arcs.map((a) => (
            <circle
              key={a.key}
              cx="100"
              cy="100"
              r={R}
              fill="none"
              strokeWidth={STROKE}
              strokeLinecap="butt"
              className="donut__arc"
              data-cat={a.cat}
              data-dim={selected && selected !== a.key ? "true" : undefined}
              strokeDasharray={`${a.len} ${C - a.len}`}
              strokeDashoffset={-a.offset}
              transform="rotate(-90 100 100)"
            />
          ))}
        </svg>
        {selected ? (
          <div className="donut__center">
            {(() => {
              const g = groups.find((x) => x.key === selected);
              return g ? (
                <>
                  <span className="donut__pick num">{formatMoney(g.amount, currency)}</span>
                  <span className="donut__caption">{categoryLabel(categoryKey(g.key))}</span>
                </>
              ) : null;
            })()}
          </div>
        ) : null}
      </div>
      <ul className="catpills" aria-label={t("money.analytics.by_category")}>
        {groups.map((g) => {
          const cat = categoryKey(g.key);
          return (
            <li key={g.key}>
              <button type="button" className="catpill" data-cat={cat} aria-pressed={selected === g.key} onClick={() => onSelect?.(g.key)}>
                <span className="catpill__badge" data-cat={cat}>
                  <Icon name={categoryIcon(cat)} size={14} />
                </span>
                <span className="catpill__name">{categoryLabel(cat)}</span>
                <span className="catpill__sum num">{formatMoney(g.amount, currency)}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
