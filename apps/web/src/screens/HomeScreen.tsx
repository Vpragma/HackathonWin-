import { useMemo, type ReactNode } from "react";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { buildInsights, useHomeExtras } from "../home/Dashboard";
import { AccountsTiles, AwaitingTile, HeroBalance, QuickActions, RecentTile, SpendingTile, UpcomingTile } from "../home/Widgets";
import { todayIso } from "../money/num";
import { useLoad } from "../money/useLoad";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";
import { AssistantSays } from "../v4/AssistantSays";
import { nearestDue } from "../v4/due";
import { assistantName } from "../v4/face";

/**
 * «Обзор» — то, что помощник видит в банке (docs/17, «Продукт», п. 3): остаток с быстрыми действиями — единственное
 * цветное поле экрана, — «Ждут подписи», что заметил помощник, траты, ближайшие платежи, другие счета, операции.
 * Раскладка одна; `sections` — разделы банка строками (на телефоне стоят под остатком).
 */
export function HomeScreen({ sections }: { sections?: ReactNode }) {
  const { session } = useSession();
  const { overview, reloadOverview, refreshKey, ask, draft, busy, send, openChat } = useShell();
  const { obligations, invoices, loans, failed: extrasFailed } = useHomeExtras(refreshKey);
  const ready = overview.status === "ready" ? overview.data : null;
  const today = todayIso();
  const monthStart = `${today.slice(0, 7)}-01`;
  const spending = useLoad((api, token) => api.money.spending(token, monthStart, today, "category"), [monthStart, today, refreshKey]);
  const insights = useMemo(() => (ready ? buildInsights(ready.documents, invoices, obligations, { drafts: false }) : []), [ready, invoices, obligations]);
  const due = nearestDue(obligations, today);
  if (!session) return null;

  return (
    <div className="home2" aria-busy={overview.status === "loading"}>
      <header className="page4__head">
        <h1 className="page4__title">{t("v4.nav.overview")}</h1>
      </header>

      {ready && !extrasFailed ? (
        <AssistantSays status={false}>
          <p>
            {due ? due.line : t("v6.voice.bank_clear")}{" "}
            <button type="button" className="says__link" disabled={busy} onClick={() => ask(due ? due.ask : t("v6.voice.bank_ask"))}>
              {t(due ? "v6.due.action" : "v6.voice.bank_action")}
            </button>
          </p>
        </AssistantSays>
      ) : null}

      <div className="home2__bank">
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
        ) : ready ? (
          <HeroBalance accounts={ready.accounts} />
        ) : null}
        <QuickActions
          onDraft={draft}
          onFile={(file) => {
            openChat();
            void send("", undefined, file);
          }}
        />
      </div>

      {sections}

      {ready ? (
        <div className="home2__tiles">
          <AwaitingTile documents={ready.documents} />
          <SpendingTile
            report={spending.state.status === "ready" ? spending.state.data : null}
            failed={spending.state.status === "error"}
            onRetry={spending.reload}
            onAsk={ask}
            monthIndex={Number(today.slice(5, 7)) - 1}
          />
          <InsightTile items={insights.filter((x) => !x.id.startsWith("obl-"))} onAsk={ask} disabled={busy} />
          <UpcomingTile obligations={obligations} loans={loans} failed={extrasFailed} />
          <AccountsTiles accounts={ready.accounts} />
          <RecentTile transactions={ready.transactions} />
        </div>
      ) : null}
    </div>
  );
}

/** Что ещё заметил помощник: строка и вопрос ему в одно касание. Срок недели — его фразой вверху экрана. */
function InsightTile({ items, onAsk, disabled }: { items: ReturnType<typeof buildInsights>; onAsk: (text: string) => void; disabled?: boolean }) {
  return (
    <section className="tile tile--insights" aria-labelledby="insights-tile-title">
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
