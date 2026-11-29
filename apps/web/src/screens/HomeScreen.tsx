import { useMemo, useState } from "react";
import { ChatPanel } from "../chat/ChatPanel";
import { Icon } from "../components/Icon";
import { useNarrow } from "../components/useNarrow";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { AccountsCard, AwaitingCard, buildInsights, Greeting, Insights, RecentCard, UpcomingCard, useHomeExtras } from "../home/Dashboard";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { t, tList } from "../texts";

type View = "assistant" | "overview";

/**
 * Главный экран (docs/11, раздел 4, п. 3): приветствие, крупное поле «Что сделать?», находки помощника
 * и последние операции; справа — счета, «ждут вашей подписи» и ближайшие платежи. Пустого листа нет.
 * Когда разговор начат, центр занимает он, а колонка справа остаётся справкой.
 * На телефоне — переключатель «Помощник / Обзор».
 */
export function HomeScreen() {
  const { session } = useSession();
  const { turns, busy, send, overview, reloadOverview, bankChanged, refreshKey } = useShell();
  const narrow = useNarrow();
  const [view, setView] = useState<View>("assistant");
  const { obligations, invoices, loans } = useHomeExtras(refreshKey);
  const ready = overview.status === "ready" ? overview.data : null;

  // Подсказки помощнику из данных банка: документ на подписи, последнее списание.
  const suggestions = useMemo(() => {
    const out: string[] = [];
    if (ready) {
      const waiting = ready.documents.find((d) => d.status === "AWAITING_SIGNATURE" || d.status === "DRAFT");
      if (waiting) out.push(t("chat.suggest.document", { doc_number: waiting.number }));
      const debit = ready.transactions.find((tr) => tr.direction === "debit");
      if (debit) out.push(t("chat.suggest.debit", { amount: formatMoney(debit.amount, debit.currency), date: formatDate(debit.booked_at) }));
    }
    for (const s of tList("chat.suggestions")) if (out.length < 4) out.push(s);
    return out;
  }, [ready]);

  const insights = useMemo(() => (ready ? buildInsights(ready.documents, invoices, obligations) : []), [ready, invoices, obligations]);
  if (!session) return null;
  const talking = turns.length > 0;

  const state =
    overview.status === "loading" ? (
      <div className="card skeleton-card" role="status" aria-label={t("home.loading")}>
        <span className="skeleton skeleton--title" />
        <span className="skeleton skeleton--amount" />
        <span className="skeleton skeleton--line" />
        <span className="skeleton skeleton--line" />
      </div>
    ) : overview.status === "error" ? (
      <div className="notice notice--danger" role="alert">
        <p>{t("home.load_error")}</p>
        <button type="button" className="button button--secondary" onClick={reloadOverview}>
          {t("actions.retry")}
        </button>
      </div>
    ) : null;

  return (
    <div className="home" data-talk={talking ? "true" : undefined} data-view={narrow ? view : undefined}>
      <div className="home__center">
        <ChatPanel
          turns={turns}
          busy={busy}
          send={send}
          onBankChanged={bankChanged}
          suggestions={suggestions}
          intro={<Greeting />}
          below={
            ready ? (
              <div className="home__below">
                <Insights items={insights} onAsk={(text) => void send(text)} disabled={busy} />
                <RecentCard transactions={ready.transactions} />
              </div>
            ) : null
          }
        />
      </div>

      <aside className="home__aside" aria-label={t("nav.overview")} aria-busy={overview.status === "loading"}>
        {state}
        {ready ? (
          <>
            <AccountsCard accounts={ready.accounts} />
            <AwaitingCard documents={ready.documents} />
            <UpcomingCard obligations={obligations} loans={loans} />
          </>
        ) : null}
      </aside>

      <div className="viewswitch" role="group" aria-label={t("nav.menu")}>
        <button type="button" className="viewswitch__item" aria-pressed={view === "assistant"} onClick={() => setView("assistant")}>
          <Icon name="assistant" size={18} />
          {t("nav.assistant")}
        </button>
        <button type="button" className="viewswitch__item" aria-pressed={view === "overview"} onClick={() => setView("overview")}>
          <Icon name="wallet" size={18} />
          {t("nav.overview")}
        </button>
      </div>
    </div>
  );
}
