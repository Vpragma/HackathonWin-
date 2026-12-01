import { useMemo, type ReactNode } from "react";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { formatDate } from "../format/date";
import { shortIban } from "../format/iban";
import { formatMoney } from "../format/money";
import { buildInsights, useHomeExtras } from "../home/Dashboard";
import { AccountsTiles, AwaitingTile, QuickActions, RecentTile, SpendingTile, UpcomingTile } from "../home/Widgets";
import { kop, monthsBack, spokenMonth, todayIso } from "../money/num";
import { useLoad } from "../money/useLoad";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { t, tList } from "../texts";
import { AssistantSays } from "../v4/AssistantSays";
import { nearestDue } from "../v4/due";
import { assistantName } from "../v4/face";
import { balanceByDay, MoneyNet } from "../v7/MoneyPicture";
import { Paper, PaperAmount, PaperCell, PaperCells, PaperHead } from "../v7/Paper";

/**
 * «Обзор» — выписка по счёту листом (вид v7): остаток, живая картина денег — остаток по дням гравюрой, — сколько пришло и
 * ушло в этом месяце, действия. Рядом: срок из календаря банка, бумаги, которые ждут подписи, операции, на что ушло.
 * Все числа — строки банка; картина строится из тех же операций и ничего не складывает для показа.
 */
export function HomeScreen({ sections }: { sections?: ReactNode }) {
  const { session } = useSession();
  const { overview, reloadOverview, refreshKey, ask, draft, busy, send, openChat } = useShell();
  const { obligations, invoices, loans, failed: extrasFailed } = useHomeExtras(refreshKey);
  const ready = overview.status === "ready" ? overview.data : null;
  const today = todayIso();
  // речь — о текущем месяце, а пока операций в нём мало — о прошлом; то же правило у главной
  const spoken = ready ? spokenMonth(today, ready.transactions) : null;
  const main = ready ? (ready.accounts.find((a) => a.account.is_default) ?? ready.accounts[0]) : undefined;
  // картина — за прошлый месяц и этот: одного месяца в первые его дни на рисунок не хватает
  const since = monthsBack(today, 2);
  const statement = useLoad(async (api, token) => (main ? api.money.statement(token, main.account.id, { from: since, to: today }) : null), [main?.account.id, since, today, refreshKey]);
  const spending = useLoad(async (api, token) => (spoken ? api.money.spending(token, spoken.from, spoken.to, "category") : null), [spoken?.from, spoken?.to, refreshKey]);
  const insights = useMemo(() => (ready ? buildInsights(ready.documents, invoices, obligations, { drafts: false }) : []), [ready, invoices, obligations]);
  const due = nearestDue(obligations, today);
  const st = statement.state.status === "ready" ? statement.state.data : null;
  const days = useMemo(() => (st ? balanceByDay(st.closing_balance, st.transactions ?? [], since, today) : []), [st, since, today]);
  if (!session) return null;

  const month = st?.months?.find((m) => m.month === spoken?.key);
  const monthIn = tList("v2.months_in")[spoken?.index ?? Number(today.slice(5, 7)) - 1] ?? "";
  // подпись «Траты в …» — по самому отчёту: пока новый не пришёл, прежние числа не называются другим месяцем
  const report = spending.state.status === "ready" ? spending.state.data : null;
  // «больше» — только рядом с числами: они стоят на листе в графах «Пришло» и «Ушло»
  const voice = month ? t(kop(month.credit) >= Math.abs(kop(month.debit)) ? "v7.bank.more_in" : "v7.bank.more_out", { month: monthIn }) : t("v7.bank.quiet", { month: monthIn });

  return (
    <div className="home2 b7" aria-busy={overview.status === "loading"}>
      <header className="page4__head">
        <h1 className="page4__title">{t("v4.nav.overview")}</h1>
      </header>

      <div className="b7__left">
        <Paper plain className="home2__bank b7-account" data-enter="true">
          {overview.status === "loading" ? (
            <div className="hero hero--loading" role="status" aria-label={t("home.loading")}>
              <span className="skeleton skeleton--title" />
              <span className="skeleton skeleton--hero" />
            </div>
          ) : overview.status === "error" ? (
            <div className="notice notice--danger" role="alert">
              <p>{t("home.load_error")}</p>
              <button type="button" className="button button--secondary" onClick={reloadOverview}>
                {t("actions.retry")}
              </button>
            </div>
          ) : main?.balance ? (
            <section aria-label={`${t("v7.bank.statement")}: ${main.account.title} ${shortIban(main.account.iban)}`}>
              <PaperHead
                as="h2"
                id="hero-title"
                title={t("v7.bank.statement")}
                note={
                  <>
                    <BankText value={main.account.title} /> {shortIban(main.account.iban)} · {formatDate(today)}
                  </>
                }
                seed={main.account.iban}
              />
              <PaperAmount amount={main.balance.available} currency={main.balance.currency} label={t("v2.available")} name={`${t("v2.available")}: ${formatMoney(main.balance.available, main.balance.currency)}`} />
              {st ? <MoneyNet days={days} items={st.transactions ?? []} label={t("v7.bank.picture", { from: formatDate(since), to: formatDate(today) })} right={t("v7.bank.today")} /> : null}
              {month ? (
                <PaperCells>
                  <PaperCell half label={t("v7.bank.came", { month: monthIn })}>
                    <span className="amount" data-dir="in">
                      {formatMoney(month.credit, undefined, { showPlus: true })}
                    </span>
                  </PaperCell>
                  <PaperCell half label={t("v7.bank.went", { month: monthIn })}>
                    <span className="amount">{formatMoney(month.debit.startsWith("-") ? month.debit : `-${month.debit}`)}</span>
                  </PaperCell>
                </PaperCells>
              ) : null}
            </section>
          ) : null}
          <QuickActions
            onDraft={draft}
            onFile={(file) => {
              openChat();
              void send("", undefined, file);
            }}
          />
        </Paper>
        {/* слева — деньги: счёт, другие счета, на что ушло, операции; справа — голос, сроки и бумаги */}
        {ready ? <AccountsTiles accounts={ready.accounts} /> : null}
        {ready ? (
          <SpendingTile
            report={report}
            failed={spending.state.status === "error"}
            onRetry={spending.reload}
            onAsk={ask}
            monthIndex={report ? Number(report.date_from.slice(5, 7)) - 1 : (spoken?.index ?? 0)}
          />
        ) : null}
        {ready ? <RecentTile transactions={ready.transactions} /> : null}
        {ready ? <UpcomingTile obligations={obligations} loans={loans} failed={extrasFailed} /> : null}
      </div>

      <div className="b7__right">
        {ready && st ? (
          <AssistantSays status={false}>
            <p>
              {voice}{" "}
              <button type="button" className="says__link" disabled={busy} onClick={() => ask(t("v6.voice.ops_action"))}>
                {t("v6.voice.ops_action")}
              </button>
            </p>
          </AssistantSays>
        ) : null}
        {due ? (
          // бумаги ещё нет: пунктир, а не лист; нажали — помощник подготовит
          <button type="button" className="b7-due p7-scope" disabled={busy} onClick={() => ask(due.ask)}>
            <span className="p7-row__t">
              <span className="p7-row__n">{due.what}</span>
              <span className="p7-row__s">{due.label}</span>
            </span>
            <span className="p7-row__a amount">{due.amount}</span>
            <Icon name="chevron-right" size={18} />
          </button>
        ) : null}
        {ready ? (
          <div className="home2__tiles">
            <AwaitingTile documents={ready.documents} />
            <InsightTile items={insights.filter((x) => !x.id.startsWith("obl-"))} onAsk={ask} disabled={busy} />
          </div>
        ) : null}
        {sections}
      </div>
    </div>
  );
}

/** Что ещё заметил помощник: строка и вопрос ему в одно касание. Срок недели — отдельной строкой рядом с листом. */
function InsightTile({ items, onAsk, disabled }: { items: ReturnType<typeof buildInsights>; onAsk: (text: string) => void; disabled?: boolean }) {
  return (
    <section className="tile tile--insights p7-scope" data-empty={items.length ? undefined : "true"} aria-labelledby="insights-tile-title">
      <header className="tile__head">
        <h2 id="insights-tile-title" className="tile__title">
          {t("v6.noticed", { name: assistantName() })}
        </h2>
      </header>
      {items.length === 0 ? (
        <p className="tile__empty">{t("v2.tile.insights_none")}</p>
      ) : (
        <ul className="rows">
          {items.slice(0, 2).map((it) => (
            <li key={it.id}>
              <button type="button" className="row row--button" disabled={disabled} onClick={() => onAsk(it.ask)}>
                <span className="row__who">
                  <BankText className="row__name" value={it.title} />
                  <BankText className="row__meta" value={it.text} />
                </span>
                <Icon name="chevron-right" size={18} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
