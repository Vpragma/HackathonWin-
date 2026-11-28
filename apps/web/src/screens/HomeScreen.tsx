import { useCallback, useMemo, useState } from "react";
import { AppHeader } from "../components/AppHeader";
import { BankRail } from "../components/BankRail";
import { BankText } from "../components/BankText";
import { DocumentsList } from "../components/DocumentsList";
import { useNarrow } from "../components/useNarrow";
import { ChatPanel } from "../chat/ChatPanel";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { PhoneWindow } from "../sign/PhoneWindow";
import { useSession } from "../session/SessionProvider";
import { t, tList } from "../texts";
import { useBankOverview } from "./useBankOverview";
import { FaultConsole, useFaultCount } from "../service/FaultConsole";
import { ServicePanel, usePanel } from "../service/ServicePanel";
import { ModelView, TraceJournal } from "../service/TracePanels";

type Tab = "accounts" | "documents" | "assistant";

const TABS: { id: Tab; label: () => string }[] = [
  { id: "accounts", label: () => t("nav.accounts") },
  { id: "documents", label: () => t("nav.documents") },
  { id: "assistant", label: () => t("nav.assistant") },
];

/**
 * Главный экран (work/DESIGN.md, 6.28): помощник — главный герой, широкая область разговора справа;
 * банк — колонка слева на полотне. На 390 — вкладки, помощник открыт по умолчанию.
 */
export function HomeScreen() {
  const { session, logout } = useSession();
  const narrow = useNarrow();
  const [refreshKey, setRefreshKey] = useState(0);
  const { state, reload } = useBankOverview(refreshKey);
  const [tab, setTab] = useState<Tab>(() => (narrow ? "assistant" : "accounts"));
  // Помощник что-то сделал или человек подписал — данные банка перечитываются (без мерцания).
  const bankChanged = useCallback(() => setRefreshKey((n) => n + 1), []);
  const { panel, open, close } = usePanel();
  const faultCount = useFaultCount(refreshKey);

  // Подсказки помощнику из данных банка (6.12): документ на подписи, последнее списание.
  const suggestions = useMemo(() => {
    const out: string[] = [];
    if (state.status === "ready") {
      const waiting = state.data.documents.find((d) => d.status === "AWAITING_SIGNATURE" || d.status === "DRAFT");
      if (waiting) out.push(t("chat.suggest.document", { doc_number: waiting.number }));
      const debit = state.data.transactions.find((tr) => tr.direction === "debit");
      if (debit) out.push(t("chat.suggest.debit", { amount: formatMoney(debit.amount, debit.currency), date: formatDate(debit.booked_at) }));
    }
    for (const s of tList("chat.suggestions")) if (out.length < 3) out.push(s);
    return out;
  }, [state]);
  if (!session) return null;

  const phone = <PhoneWindow />;

  return (
    <div className="home" data-tab={tab}>
      <AppHeader
        client={session.client}
        onLogout={() => void logout()}
        extra={
          faultCount === null ? null : (
            <span className="app-header__faults">
              <button type="button" className="button button--text" aria-pressed={panel?.kind === "faults"} onClick={() => (panel?.kind === "faults" ? close() : open({ kind: "faults" }))}>
                {t("faults.title")}
              </button>
              {faultCount > 0 ? <span className="app-header__fault-count">{t("faults.count", { count: String(faultCount) })}</span> : null}
            </span>
          )
        }
      />

      <main className="home__bank" aria-busy={state.status === "loading"}>
        <p className="client-strip">
          <BankText className="client-strip__name" value={session.client.short_name} />
          <span className="client-strip__unp num">{t("home.client_unp", { unp: session.client.unp })}</span>
        </p>
        {state.status === "loading" ? (
          <p className="home__state" role="status">
            {t("home.loading")}
          </p>
        ) : null}
        {state.status === "error" ? (
          <div className="home__state notice notice--danger" role="alert">
            <p>{t("home.load_error")}</p>
            <button type="button" className="button button--secondary" onClick={reload}>
              {t("actions.retry")}
            </button>
          </div>
        ) : null}
        {state.status === "ready" ? (
          <>
            <div className="home__section home__section--accounts">
              <BankRail
                accounts={state.data.accounts}
                documents={state.data.documents}
                transactions={state.data.transactions}
                footer={narrow ? null : phone}
              />
            </div>
            <div className="home__section home__section--documents">
              <DocumentsList items={state.data.documents} />
            </div>
          </>
        ) : null}
      </main>

      <div className="home__assistant">
        <ChatPanel onBankChanged={bankChanged} suggestions={suggestions} />
      </div>

      <nav className="tabbar" aria-label={t("nav.menu")}>
        {TABS.map((item) => (
          <button key={item.id} type="button" className="tabbar__item" aria-pressed={tab === item.id} onClick={() => setTab(item.id)}>
            {item.label()}
          </button>
        ))}
      </nav>

      {panel ? (
        <ServicePanel title={panel.kind === "faults" ? t("faults.title") : panel.kind === "journal" ? t("journal.title") : t("model_view.title")} onClose={close}>
          {panel.kind === "faults" ? <FaultConsole onChanged={bankChanged} /> : null}
          {panel.kind === "journal" ? <TraceJournal traceId={panel.traceId} /> : null}
          {panel.kind === "model" ? <ModelView traceId={panel.traceId} /> : null}
        </ServicePanel>
      ) : null}

      {/* На узком экране «телефон» — уведомление сверху, на широком — внизу колонки банка. */}
      {narrow ? phone : null}
    </div>
  );
}
