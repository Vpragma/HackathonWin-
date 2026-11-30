import { useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import type { SavingFinding } from "../contracts/bank_money";
import { categoryKey, categoryLabel } from "../format/category";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { useShell } from "../shell/ShellContext";
import { EmptyNote } from "../v4/Art";
import { PaperHead } from "../v7/Paper";
import { AssistantSays } from "../v4/AssistantSays";
import { BackToBank } from "../v4/BackToBank";
import { hasAgentText, hasText, t, tAgent, type AgentTextKey } from "../texts";
import { BarList, Legend, MonthColumns, type BarRow, type Column } from "./charts";
import { shareText as share, SpendingDonut } from "./Donut";
import { lastMonths, monthBounds } from "./num";
import { Loaded, monthLabel, Operations, Panel, seasonLabel, Segmented } from "./parts";
import { readPreset, type Preset } from "./preset";
import "./fixed-note.css";
import { useLoad } from "./useLoad";

type View = "chart" | "table";

/** Сколько категорий видно сразу: остальные — по кнопке, чтобы месяцы были на первом экране. */
const TOP_CATS = 5;

type Pick = { kind: "category" | "month"; key: string } | null;

/**
 * «Аналитика» (docs/10, раздел 2.6): куда уходят деньги — по категориям, по месяцам с линией дохода,
 * по временам года, «больше и меньше обычного», и находки экономии. Все цифры считает банк; нажатие
 * на столбец открывает операции, из которых он сложен; рядом — те же цифры таблицей.
 */
export function AnalyticsScreen() {
  const [params] = useSearchParams();
  const preset = useMemo(() => readPreset(params), [params]);
  return <Analytics key={params.toString()} preset={preset} />;
}

function Analytics({ preset }: { preset: Preset | null }) {
  const { overview, ask } = useShell();
  const [months, setMonths] = useState<3 | 6 | 12>(6);
  const [view, setView] = useState<View>("chart");
  // «Открыть аналитику» под ответом: тот же период и та же категория, что в ответе (круг 2, п. 7)
  const [fixed, setFixed] = useState(preset);
  const [pick, setPick] = useState<Pick>(preset?.category ? { kind: "category", key: preset.category } : null);
  const [allCats, setAllCats] = useState(Boolean(preset?.category));
  const period = useMemo(() => (fixed ? { from: fixed.from, to: fixed.to } : lastMonths(months)), [fixed, months]);
  const year = useMemo(() => lastMonths(12), []);
  const account = overview.status === "ready" ? (overview.data.accounts.find((a) => a.account.is_default) ?? overview.data.accounts[0])?.account.id : undefined;

  const categories = useLoad((api, token) => api.money.spending(token, period.from, period.to, "category"), [period.from, period.to]);
  const monthly = useLoad((api, token) => api.money.monthly(token, period.from, period.to), [period.from, period.to]);
  const seasons = useLoad((api, token) => api.money.spending(token, year.from, year.to, "season"), [year.from, year.to]);
  const trends = useLoad((api, token) => api.money.trends(token), []);
  const savings = useLoad((api, token) => api.money.savings(token), []);
  // Операции периода — для раскрытия столбца: те же строки, из которых банк сложил суммы.
  const rows = useLoad(
    async (api, token) => (account ? ((await api.money.statement(token, account, { from: period.from, to: period.to, direction: "debit" })).transactions ?? []) : []),
    [account, period.from, period.to],
  );

  const picked = useMemo(() => {
    if (!pick || rows.state.status !== "ready") return null;
    const all = rows.state.data.filter((tr) => !["transfer", "income"].includes(categoryKey(tr.spending ?? tr.category, tr.direction)));
    if (pick.kind === "category") {
      return { title: t("money.operations_of", { name: categoryLabel(categoryKey(pick.key)) }), items: all.filter((tr) => (tr.spending ?? "none") === pick.key) };
    }
    const bounds = monthBounds(pick.key);
    return { title: t("money.operations_of", { name: monthLabel(pick.key) }), items: all.filter((tr) => tr.booked_at.slice(0, 10) >= bounds.from && tr.booked_at.slice(0, 10) <= bounds.to) };
  }, [pick, rows.state]);

  const toggle = (
    <Segmented<View>
      value={view}
      label={t("money.view_label")}
      onChange={setView}
      options={[
        { value: "chart", label: t("money.view_chart"), icon: "analytics" },
        { value: "table", label: t("money.view_table"), icon: "table" },
      ]}
    />
  );

  return (
    <div className="page an6">
      <main className="page__main page__main--wide">
        <div className="page__head">
          <BackToBank />
          <h1 className="page__title">{t("nav.analytics")}</h1>
          <Segmented<0 | 3 | 6 | 12>
            value={fixed ? 0 : months}
            label={t("money.period_label")}
            onChange={(m) => {
              setFixed(null);
              if (m) setMonths(m);
              setPick(null);
            }}
            options={[
              { value: 3, label: t("money.period.m3") },
              { value: 6, label: t("money.period.m6") },
              { value: 12, label: t("money.period.m12") },
            ]}
          />
        </div>

        {fixed ? (
          <p className="statement__preset" role="status">
            <span>
              {t("money.statement.preset", {
                filter: [t("money.statement.preset_period", { from: formatDate(fixed.from), to: formatDate(fixed.to) }), fixed.category ? categoryLabel(categoryKey(fixed.category)) : ""].filter(Boolean).join(", "),
              })}
            </span>
            <button
              type="button"
              className="chip"
              onClick={() => {
                setFixed(null);
                setPick(null);
              }}
            >
              {t("money.analytics.preset_all")}
            </button>
          </p>
        ) : null}

        {categories.state.status === "ready" && (categories.state.data.groups ?? []).length ? (
          <AnalyticsNote groups={categories.state.data.groups ?? []} />
        ) : null}

        <div className="duo6 p7">
          <PaperHead as="p" title={t("money.analytics.total")} note={categories.state.status === "ready" ? `${formatDate(categories.state.data.date_from)} — ${formatDate(categories.state.data.date_to)}` : ""} seed={`analytics${months}`} />
          <section className="ring-tile" aria-labelledby="ring-title">
            <h2 id="ring-title" className="visually-hidden">
              {t("money.analytics.ring_title")}
            </h2>
            {/* кольцо — за тот же период, что и всё на экране: переключатель один (запись человека 16:20, п. 10) */}
            <Loaded state={categories.state} reload={categories.reload}>
              {(rep) => <SpendingDonut report={rep} selected={pick?.kind === "category" ? pick.key : null} />}
            </Loaded>
          </section>
          <div className="duo6__list">
            <Panel id="an-cat" title={t("money.analytics.by_category")} aside={toggle}>
              <Loaded state={categories.state} reload={categories.reload}>
                {(rep) => {
                  const groups = rep.groups ?? [];
                  const currency = rep.currency ?? "BYN";
                  const bars: BarRow[] = groups.map((g) => ({
                    key: g.key,
                    label: categoryLabel(categoryKey(g.key)),
                    value: g.amount,
                    valueText: formatMoney(g.amount, currency),
                    cat: categoryKey(g.key),
                    note: `${share(g.share_percent)} %`,
                  }));
                  return (
                    <>
                      {/* итог — в центре кольца выше и в строке «Итого» таблицы: здесь не повторяем (круг 3) */}
                      {groups.length === 0 ? <EmptyNote art="chart">{t("money.analytics.empty")}</EmptyNote> : null}
                      {view === "chart" && bars.length > TOP_CATS ? (
                        <button type="button" className="an6__more" aria-expanded={allCats} onClick={() => setAllCats((v) => !v)}>
                          {allCats ? t("v6.less_cats") : t("v6.more_cats", { count: String(bars.length - TOP_CATS) })}
                        </button>
                      ) : null}
                      {view === "chart" ? (
                        <BarList hatch rows={allCats ? bars : bars.slice(0, TOP_CATS)} total={rep.total} label={t("money.analytics.by_category")} selected={pick?.kind === "category" ? pick.key : null} onSelect={(key) => setPick(pick?.key === key ? null : { kind: "category", key })} />
                      ) : (
                        <table className="table" aria-label={t("money.analytics.by_category")}>
                          <thead>
                            <tr>
                              <th scope="col">{t("money.table.category")}</th>
                              <th scope="col" className="amount-col">{t("money.table.amount")}</th>
                              <th scope="col" className="amount-col">{t("money.table.share")}</th>
                              <th scope="col" className="amount-col">{t("money.table.count")}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {groups.map((g) => (
                              <tr key={g.key}>
                                <th scope="row">{categoryLabel(categoryKey(g.key))}</th>
                                <td className="amount-col num">{formatMoney(g.amount, currency)}</td>
                                <td className="amount-col num">{share(g.share_percent)} %</td>
                                <td className="amount-col num">{g.count}</td>
                              </tr>
                            ))}
                          </tbody>
                          <tfoot>
                            <tr>
                              <th scope="row">{t("money.analytics.total")}</th>
                              <td className="amount-col num">{formatMoney(rep.total, currency)}</td>
                              <td />
                              <td className="amount-col num">{rep.count}</td>
                            </tr>
                          </tfoot>
                        </table>
                      )}
                    </>
                  );
                }}
              </Loaded>
            </Panel>
          </div>
        </div>
        {picked && pick?.kind === "category" ? <Operations title={picked.title} items={picked.items} onClose={() => setPick(null)} /> : null}

        <div className="analytics">
          <div className="analytics__col">
            <Panel
              id="an-month"
              title={t("money.analytics.by_month")}
              aside={<Legend items={[{ key: "income", label: t("money.analytics.income"), line: true }, { key: "expenses", label: t("money.table.expenses") }]} />}
            >
              <Loaded state={monthly.state} reload={monthly.reload}>
                {(rep) => {
                  const flows = rep.months ?? [];
                  const currency = rep.currency ?? "BYN";
                  // столбец — расходы месяца одним цветом: разбивка по категориям уже в кольце и списке рядом, а
                  // второй набор цветов на том же экране проверяющие читали как «несвязанные тона» (review-light)
                  const columns: Column[] = flows.map((m) => ({
                    key: m.month,
                    label: monthLabel(m.month, true),
                    segments: [{ key: "expenses", value: m.expenses }],
                    total: m.expenses,
                    totalText: formatMoney(m.expenses, currency),
                    line: m.income,
                    lineText: formatMoney(m.income, currency),
                  }));
                  return view === "chart" ? (
                    <>
                      <MonthColumns columns={columns} label={t("money.analytics.by_month")} lineLabel={t("money.analytics.income")} selected={pick?.kind === "month" ? pick.key : null} onSelect={(key) => setPick(pick?.key === key ? null : { kind: "month", key })} />
                    </>
                  ) : (
                    <table className="table" aria-label={t("money.analytics.by_month")}>
                      <thead>
                        <tr>
                          <th scope="col">{t("money.table.month")}</th>
                          <th scope="col" className="amount-col">{t("money.analytics.income")}</th>
                          <th scope="col" className="amount-col">{t("money.table.expenses")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {flows.map((m) => (
                          <tr key={m.month}>
                            <th scope="row">{monthLabel(m.month)}</th>
                            <td className="amount-col num">{formatMoney(m.income, currency)}</td>
                            <td className="amount-col num">{formatMoney(m.expenses, currency)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  );
                }}
              </Loaded>
            </Panel>
            {picked && pick?.kind === "month" ? <Operations title={picked.title} items={picked.items} onClose={() => setPick(null)} /> : null}
            <Panel id="an-trend" title={t("money.analytics.trends")} sub={trends.state.status === "ready" ? t("money.analytics.trends_sub", { month: monthLabel(trends.state.data.month) }) : undefined}>
              <Loaded state={trends.state} reload={trends.reload}>
                {(rep) => {
                  const currency = rep.currency ?? "BYN";
                  const moved = (rep.trends ?? []).filter((x) => x.direction !== "same").sort((a, b) => Math.abs(Number(b.diff)) - Math.abs(Number(a.diff)));
                  if (moved.length === 0) return <p className="empty">{t("money.analytics.trends_empty")}</p>;
                  const bars: BarRow[] = moved.slice(0, 7).map((x) => ({
                    key: x.key,
                    label: categoryLabel(categoryKey(x.key)),
                    value: x.current,
                    valueText: formatMoney(x.current, currency),
                    cat: categoryKey(x.key),
                    tone: x.direction === "up" ? "up" : "down",
                    baseline: x.usual,
                    baselineText: t("money.analytics.usual", { amount: formatMoney(x.usual, currency) }),
                    note: x.diff_percent === null || x.diff_percent === undefined ? t("money.analytics.new_spend") : `${x.direction === "up" ? "+" : "−"}${Math.abs(x.diff_percent)} %`,
                  }));
                  return <BarList rows={bars} label={t("money.analytics.trends")} />;
                }}
              </Loaded>
            </Panel>
            <Panel id="an-season" title={t("money.analytics.by_season")} sub={t("money.analytics.by_season_sub")}>
              <Loaded state={seasons.state} reload={seasons.reload}>
                {(rep) => (
                  <BarList
                    label={t("money.analytics.by_season")}
                    rows={(rep.groups ?? []).map((g) => ({ key: g.key, label: seasonLabel(g.key), value: g.amount, valueText: formatMoney(g.amount, rep.currency ?? "BYN"), note: `${share(g.share_percent)} %` }))}
                  />
                )}
              </Loaded>
            </Panel>
          </div>
        </div>

        <Panel id="an-save" title={t("money.savings.title")} sub={t("money.savings.sub")} wide>
          <Loaded state={savings.state} reload={savings.reload}>
            {(rep) =>
              (rep.findings ?? []).length === 0 ? (
                <EmptyNote art="coins">{t("money.savings.empty")}</EmptyNote>
              ) : (
                <ul className="findings">
                  {[...(rep.findings ?? [])]
                    .sort((a, b) => Number(a.kind === "category_growth") - Number(b.kind === "category_growth") || Number(b.amount_year) - Number(a.amount_year))
                    .map((f) => (
                      <Finding key={f.kind} finding={f} currency={rep.currency ?? "BYN"} onAsk={ask} />
                    ))}
                </ul>
              )
            }
          </Loaded>
        </Panel>
      </main>
    </div>
  );
}

function Finding({ finding, currency, onAsk }: { finding: SavingFinding; currency: string; onAsk: (text: string) => void }) {
  const v = (finding.values ?? {}) as Record<string, unknown>;
  const str = (name: string) => String(v[name] ?? "");
  const money = (name: string) => formatMoney(str(name), currency);
  const titleKey = `money.savings.kinds.${finding.kind}`;
  let note = "";
  let action: { label: string; phrase: string } | null = null;
  if (finding.kind === "tariff_plan") {
    note = t("money.savings.notes.tariff_plan", { plan: str("best_plan"), best: money("best_cost"), current: money("current_cost"), months: str("months") });
    action = { label: t("money.savings.actions.switch_plan", { plan: str("best_plan") }), phrase: t("money.savings.phrases.switch_plan", { plan: str("best_plan") }) };
  } else if (finding.kind === "subscriptions") {
    note = t("money.savings.notes.subscriptions", { count: str("count") });
  } else if (finding.kind === "category_growth") {
    note = t("money.savings.notes.category_growth", { category: categoryLabel(categoryKey(str("category"))), month: monthLabel(str("month")), current: money("current"), usual: money("usual") });
  } else if (finding.kind === "duplicates") {
    note = t("money.savings.notes.duplicates", { count: str("count") });
  } else if (finding.kind === "cash_fees") {
    note = t("money.savings.notes.cash_fees", { count: str("count") });
  } else if (finding.kind === "idle_balance") {
    note = t("money.savings.notes.idle_balance", { min_balance: money("min_balance"), deposit: str("deposit"), rate: str("rate").replace(".", ",") });
    action = { label: t("money.savings.actions.open_deposit"), phrase: t("money.savings.phrases.open_deposit", { deposit: str("deposit") }) };
  } else if (finding.kind === "missed_cashback") {
    note = t("money.savings.notes.missed_cashback", { card: str("card"), month: money("net_month") });
    action = { label: t("money.savings.actions.order_card"), phrase: t("money.savings.phrases.order_card", { card: str("card") }) };
  }
  const amount = formatMoney(finding.amount_year, currency);
  return (
    <li className="finding" data-kind={finding.kind}>
      <div className="finding__head">
        <h3 className="finding__title">{hasText(titleKey) ? t(titleKey) : finding.kind}</h3>
        <span className="finding__amount num">{finding.kind === "duplicates" ? amount : t("money.savings.per_year", { amount })}</span>
      </div>
      <p className="finding__note">{note}</p>
      {action ? (
        <button type="button" className="button button--secondary button--sm" onClick={() => onAsk(action.phrase)}>
          {action.label}
        </button>
      ) : null}
    </li>
  );
}

/** Голос помощника над кольцом: на что уходит больше всего и вопрос, который можно задать. Доля — в самом кольце. */
function AnalyticsNote({ groups }: { groups: { key: string; share_percent: string; amount: string }[] }) {
  const top = [...groups].sort((a, b) => Number(b.share_percent) - Number(a.share_percent))[0];
  const label = categoryLabel(categoryKey(top.key));
  const category = label.charAt(0).toLowerCase() + label.slice(1); // «на поездки», а не «на Поездки»
  const { ask } = useShell();
  return (
    <AssistantSays status={false}>
      <p>
        {t("v4.an.says", { category: hasAgentText(`money.categories_on.${top.key}`) ? tAgent(`money.categories_on.${top.key}` as AgentTextKey) : t("v4.an.on", { category }) })}{" "}
        <button type="button" className="says__link" onClick={() => ask(t("v4.an.ask", { category }))}>
          {t("v4.an.ask_label")}
        </button>
      </p>
    </AssistantSays>
  );
}
