import type { SpendingReport } from "../contracts/bank_money";
import { Icon } from "../components/Icon";
import { categoryIcon, categoryKey, categoryLabel } from "../format/category";
import { formatMoney } from "../format/money";
import { HeroMoney } from "../home/Widgets";
import { t } from "../texts";

const R = 70;
const STROKE = 20;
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
    const share = Number(g.share_percent);
    const mid = ((offset + ((share / 100) * C) / 2) / C) * 2 * Math.PI - Math.PI / 2; // середина дуги, от «12 часов»
    const arc = { key: g.key, cat: categoryKey(g.key), len, offset, share, bx: 100 + R * Math.cos(mid), by: 100 + R * Math.sin(mid) };
    offset += (Number(g.share_percent) / 100) * C;
    return arc;
  });
  const label = groups.map((g) => `${categoryLabel(categoryKey(g.key))}: ${formatMoney(g.amount, currency)}, ${g.share_percent} %`).join("; ");
  return (
    <div className="donut">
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
          {/* значки категорий на кольце, как у образца (круг 6: «немое кольцо»): на дугах от 7 % */}
          {arcs
            .filter((a) => a.share >= 8)
            .map((a) => (
              <g key={`b-${a.key}`} className="donut__badge" data-cat={a.cat} transform={`translate(${a.bx - 11} ${a.by - 11})`}>
                <circle cx="11" cy="11" r="11" className="donut__badge-bg" />
                <g transform="translate(4 4)">
                  <Icon name={categoryIcon(a.cat)} size={14} />
                </g>
              </g>
            ))}
        </svg>
        {/* итог — в центре кольца, как у доноров; выбрана категория — её сумма */}
        <div className="donut__center">
          {(() => {
            const g = selected ? groups.find((x) => x.key === selected) : undefined;
            return g ? (
              <>
                <span className="donut__pick num">{formatMoney(g.amount, currency)}</span>
                <span className="donut__caption">{categoryLabel(categoryKey(g.key))}</span>
              </>
            ) : (
              <>
                <HeroMoney amount={report.total} currency={currency} className="donut__total" />
                <span className="donut__caption">{t("money.analytics.total")}</span>
              </>
            );
          })()}
        </div>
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
