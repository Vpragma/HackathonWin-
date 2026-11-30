import { useId } from "react";
import type { SpendingReport } from "../contracts/bank_money";
import { categoryKey, categoryLabel } from "../format/category";
import { formatMoney } from "../format/money";
import { HeroMoney } from "../home/Widgets";
import { t } from "../texts";
import { HATCHES, HatchDefs } from "../v7/MoneyPicture";

const R = 80;
const STROKE = 24;
const C = 2 * Math.PI * R;
const GAP = 3; // просвет между дугами, px по окружности

/**
 * Кольцо трат по категориям (docs/12, раздел 2, по образцу T-Bank): сверху — сумма периода, главное число экрана; кольцо
 * со свечением стоит прямо на плитке, значки — на самих дугах; в центре — самая большая доля или выбранная категория.
 * Доли считает банк (share_percent), интерфейс ничего не складывает: длина дуги — только рисунок.
 */
export function SpendingDonut({ report, selected }: { report: SpendingReport; selected?: string | null }) {
  const currency = report.currency ?? "BYN";
  const groups = (report.groups ?? []).filter((g) => Number(g.share_percent) > 0);
  const id = useId().replace(/:/g, "");
  let offset = 0;
  const arcs = groups.map((g) => {
    const share = Number(g.share_percent);
    const part = (share / 100) * C;
    const len = Math.max(0, part - (groups.length > 1 ? GAP : 0));
    const arc = { key: g.key, cat: categoryKey(g.key), len, offset };
    offset += part;
    return arc;
  });
  const label = groups.map((g) => `${categoryLabel(categoryKey(g.key))}: ${formatMoney(g.amount, currency)}, ${g.share_percent} %`).join("; ");
  const shown = groups.find((g) => g.key === selected) ?? groups.reduce<(typeof groups)[number] | undefined>((top, g) => (!top || Number(g.share_percent) > Number(top.share_percent) ? g : top), undefined);
  const ring = arcs.map((a, i) => (
    <circle
      key={a.key}
      cx="100"
      cy="100"
      r={R}
      fill="none"
      style={{ stroke: i === 0 ? "currentColor" : i < HATCHES ? `url(#${id}-${i})` : "none" }}
      strokeWidth={STROKE}
      strokeLinecap="butt"
      className="donut__arc"
      data-cat={a.cat}
      data-dim={selected && selected !== a.key ? "true" : undefined}
      strokeDasharray={`${a.len} ${C - a.len}`}
      strokeDashoffset={-a.offset}
      transform="rotate(-90 100 100)"
    />
  ));
  return (
    <div className="donut">
      <div className="donut__head">
        <HeroMoney amount={report.total} currency={currency} className="donut__total" />
        <p className="donut__caption">{t("money.analytics.total")}</p>
        {/* тем, кто слушает экран, те же части читает список ниже */}
        <ul className="k7 donut__legend" aria-hidden="true">
          {groups.slice(0, 3).map((g, i) => (
            <li key={g.key} className="k7__row">
              <span className="k7__swatch h7" data-hatch={i} />
              <span>{categoryLabel(categoryKey(g.key))}</span>
              <span className="k7__sum num">{`${shareText(g.share_percent)} %`}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className="donut__ring">
        <svg viewBox="0 0 200 200" className="donut__svg" role="img" aria-label={label || t("money.analytics.empty")}>
          <HatchDefs id={id} />
          <circle cx="100" cy="100" r={R} className="donut__track" strokeWidth={STROKE} fill="none" />
          {ring}
          <circle cx="100" cy="100" r={R + STROKE / 2} className="donut__rim" fill="none" />
          <circle cx="100" cy="100" r={R - STROKE / 2} className="donut__rim" fill="none" />
        </svg>
        {shown ? (
          <div className="donut__center">
            <span className="donut__pick num">{`${shareText(shown.share_percent)} %`}</span>
            <span className="donut__name">{categoryLabel(categoryKey(shown.key))}</span>
          </div>
        ) : null}
      </div>
    </div>
  );
}

/** «19,0» рядом с «66,2»: доля всегда с одним знаком. */
export function shareText(value: string): string {
  return (value.includes(".") ? value : `${value}.0`).replace(".", ",");
}
