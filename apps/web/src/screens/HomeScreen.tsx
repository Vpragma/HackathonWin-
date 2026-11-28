import { useCallback, useState } from "react";
import { AccountsPanel } from "../components/AccountsPanel";
import { AppHeader } from "../components/AppHeader";
import { DocumentsList } from "../components/DocumentsList";
import { TransactionsList } from "../components/TransactionsList";
import { ChatPanel } from "../chat/ChatPanel";
import { PhoneWindow } from "../sign/PhoneWindow";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";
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
        <ChatPanel onBankChanged={bankChanged} />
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
