import { useCallback, useMemo, useState } from "react";
import { BankText } from "../components/BankText";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { t, tList } from "../texts";
import { AccountsPanel } from "../components/AccountsPanel";
import { AppHeader } from "../components/AppHeader";
import { DocumentsList } from "../components/DocumentsList";
import { TransactionsList } from "../components/TransactionsList";
import { ChatPanel } from "../chat/ChatPanel";
import { PhoneWindow } from "../sign/PhoneWindow";
import { useSession } from "../session/SessionProvider";
import { useBankOverview } from "./useBankOverview";

type Tab = "accounts" | "documents" | "assistant";

const TABS: { id: Tab; label: () => string }[] = [
  { id: "accounts", label: () => t("nav.accounts") },
  { id: "documents", label: () => t("nav.documents") },
  { id: "assistant", label: () => t("nav.assistant") },
];

/** Главный экран банка: счета, операции, документы и помощник как часть экрана. */
export function HomeScreen() {
  const { session, logout } = useSession();
  const [refreshKey, setRefreshKey] = useState(0);
  const { state, reload } = useBankOverview(refreshKey);
  const [tab, setTab] = useState<Tab>("accounts");
  // Помощник подготовил черновик или человек подписал — данные банка перечитываются (без мерцания).
  const bankChanged = useCallback(() => setRefreshKey((n) => n + 1), []);

  // Подсказки помощнику из данных банка (work/DESIGN.md, 6.12): документ на подписи, последнее списание.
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

  return (
    <div className="home" data-tab={tab}>
      <AppHeader client={session.client} onLogout={() => void logout()} />

      <main className="home__bank" aria-busy={state.status === "loading"}>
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
              {/* На 390 шапка в одну строку: имя ИП и УНП — здесь, над счетами. */}
              <p className="client-strip">
                <BankText className="client-strip__name" value={session.client.short_name} />
                <span className="client-strip__unp num">{t("home.client_unp", { unp: session.client.unp })}</span>
              </p>
              <AccountsPanel items={state.data.accounts} />
              <TransactionsList items={state.data.transactions} />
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

      <PhoneWindow />
    </div>
  );
}
