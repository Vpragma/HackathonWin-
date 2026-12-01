import { useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import type { SavingFinding } from "../contracts/bank_money";
import { categoryIcon, categoryKey, categoryLabel } from "../format/category";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { Icon } from "../components/Icon";
import { BankText } from "../components/BankText";
import { lastMonths } from "../money/num";
import { readPreset, type Preset } from "../money/preset";
import { Loaded, monthLabel, Segmented } from "../money/parts";
import { useLoad } from "../money/useLoad";
import { useShell } from "../shell/ShellContext";
import { hasText, t } from "../texts";
import { largest, percent } from "./days";
import { Block, Page } from "./parts";

const pct = (value: string): string => (value.includes(".") ? value : `${value}.0`).replace(".", ",");

/**
 * «Отчёты» второго банка: таблицы вместо кольца и столбцов — месяц за месяцем, по статьям и по получателям. Все числа
 * считает банк; полоса у числа только рисует долю.
 */
export function ReportsScreen() {
  const [params] = useSearchParams();
  const preset = useMemo(() => readPreset(params), [params]);
  return <Reports key={params.toString()} preset={preset} />;
}

function Reports({ preset }: { preset: Preset | null }) {
  const { ask } = useShell();
  const [months, setMonths] = useState<3 | 6 | 12>(6);
  // период из ссылки (с главной, из ответа): тот же месяц, что там; выбор другого срока его снимает
  const [fixed, setFixed] = useState(preset);
  const period = useMemo(() => (fixed ? { from: fixed.from, to: fixed.to } : lastMonths(months)), [fixed, months]);
  const monthly = useLoad((api, token) => api.money.monthly(token, period.from, period.to), [period.from, period.to]);
  const categories = useLoad((api, token) => api.money.spending(token, period.from, period.to, "category"), [period.from, period.to]);
  const payees = useLoad((api, token) => api.money.spending(token, period.from, period.to, "counterparty"), [period.from, period.to]);
  const savings = useLoad((api, token) => api.money.savings(token), []);

  return (
    <Page
      title={t("bankb.nav.reports")}
      aside={
        <Segmented<0 | 3 | 6 | 12>
          value={fixed ? 0 : months}
          label={t("money.period_label")}
          onChange={(m) => {
            setFixed(null);
            if (m) setMonths(m);
          }}
          options={[
            { value: 3, label: t("money.period.m3") },
            { value: 6, label: t("money.period.m6") },
            { value: 12, label: t("money.period.m12") },
          ]}
        />
      }
    >
      {fixed ? (
        <p className="statement__preset" role="status">
          <span>{t("money.statement.preset", { filter: t("money.statement.preset_period", { from: formatDate(fixed.from), to: formatDate(fixed.to) }) })}</span>
          <button type="button" className="chip" onClick={() => setFixed(null)}>
            {t("money.analytics.preset_all")}
          </button>
        </p>
      ) : null}

      <Block title={t("bankb.reports.by_month")}>
        <Loaded state={monthly.state} reload={monthly.reload}>
          {(rep) => {
            const rows = rep.months ?? [];
            const top = largest(rows.flatMap((r) => [r.income, r.expenses]));
            if (!rows.length) return <p className="bb-empty">{t("money.analytics.empty")}</p>;
            return (
              <table className="bb-table" aria-label={t("bankb.reports.by_month")}>
                <thead>
                  <tr>
                    <th scope="col">{t("money.table.month")}</th>
                    <th scope="col" className="bb-table__sum">{`${t("money.analytics.income")}, ${rep.currency ?? "BYN"}`}</th>
                    <th scope="col" className="bb-table__sum">{`${t("money.table.expenses")}, ${rep.currency ?? "BYN"}`}</th>
                  </tr>
                </thead>
                <tbody>
                  {[...rows].reverse().map((r) => (
                    <tr key={r.month}>
                      <th scope="row">{monthLabel(r.month)}</th>
                      <td className="bb-table__sum num">
                        {formatMoney(r.income)}
                        <Share kind="in" value={percent(r.income, top)} />
                      </td>
                      <td className="bb-table__sum num">
                        {formatMoney(r.expenses)}
                        <Share kind="out" value={percent(r.expenses, top)} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            );
          }}
        </Loaded>
      </Block>

      <div className="bb-cols bb-cols--even">
        <Block title={t("bankb.reports.by_category")}>
          <Loaded state={categories.state} reload={categories.reload}>
            {(rep) => (
              <ul className="bb-bars">
                {(rep.groups ?? []).map((g) => (
                  <li key={g.key}>
                    <span className="bb-bars__icon">
                      <Icon name={categoryIcon(categoryKey(g.key))} size={18} />
                    </span>
                    <span className="bb-bars__name">{categoryLabel(categoryKey(g.key))}</span>
                    <span className="bb-bars__share num">{pct(g.share_percent)} %</span>
                    <span className="bb-bars__sum num">{formatMoney(g.amount)}</span>
                  </li>
                ))}
                <li className="bb-bars__total">
                  <span className="bb-bars__name">{t("money.analytics.total")}</span>
                  <span className="bb-bars__sum num">{formatMoney(rep.total, rep.currency ?? "BYN")}</span>
                </li>
              </ul>
            )}
          </Loaded>
        </Block>
        <Block title={t("bankb.reports.by_payee")}>
          <Loaded state={payees.state} reload={payees.reload}>
            {(rep) => (
              <ul className="bb-bars">
                {(rep.groups ?? []).slice(0, 8).map((g) => (
                  <li key={g.key}>
                    <span className="bb-bars__name">
                      <BankText value={g.key} />
                    </span>
                    <span className="bb-bars__sum num">{formatMoney(g.amount)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Loaded>
        </Block>
      </div>

      <Loaded state={savings.state} reload={savings.reload}>
        {(rep) =>
          (rep.findings ?? []).length ? (
            <Block title={t("money.savings.title")}>
              <ul className="bb-rows">
                {(rep.findings ?? []).map((f) => (
                  <Finding key={f.kind} finding={f} currency={rep.currency ?? "BYN"} onAsk={ask} />
                ))}
              </ul>
            </Block>
          ) : null
        }
      </Loaded>
    </Page>
  );
}

function Share({ kind, value }: { kind: "in" | "out"; value: number }) {
  return (
    <svg className="bb-share" data-kind={kind} viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true" focusable="false">
      <rect x={100 - value} y="0" width={value} height="4" />
    </svg>
  );
}

/** Находка экономии: сколько в год и просьба помощнику. Что предложить, решает банк. */
function Finding({ finding, currency, onAsk }: { finding: SavingFinding; currency: string; onAsk: (text: string) => void }) {
  const key = `money.savings.kinds.${finding.kind}`;
  return (
    <li className="bb-row">
      <span className="bb-row__text">
        <span className="bb-row__title">{hasText(key) ? t(key) : finding.kind}</span>
        <button type="button" className="bb-row__ask" onClick={() => onAsk(t("bankb.reports.save_ask"))}>
          {t("bankb.reports.save_label")}
        </button>
      </span>
      <span className="bb-row__sum num">{t("money.savings.per_year", { amount: formatMoney(finding.amount_year, currency) })}</span>
    </li>
  );
}
