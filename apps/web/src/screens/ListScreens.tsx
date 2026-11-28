import { Link } from "react-router";
import { AppHeader } from "../components/AppHeader";
import { DocumentsList } from "../components/DocumentsList";
import { TransactionsList } from "../components/TransactionsList";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";
import { useBankOverview } from "./useBankOverview";

/** Все документы: сюда ведёт «Все документы, N» из колонки банка. */
export function DocumentsScreen() {
  return <ListPage kind="documents" />;
}

/** Выписка по основному счёту: сюда ведёт «Выписка» из колонки банка. */
export function StatementScreen() {
  return <ListPage kind="statement" />;
}

function ListPage({ kind }: { kind: "documents" | "statement" }) {
  const { session, logout } = useSession();
  const { state, reload } = useBankOverview();
  if (!session) return null;
  return (
    <div className="page">
      <AppHeader client={session.client} onLogout={() => void logout()} />
      <main className="page__main page__main--list">
        <p>
          <Link to="/">{t("actions.back")}</Link>
        </p>
        {state.status === "loading" ? <p role="status">{t("home.loading")}</p> : null}
        {state.status === "error" ? (
          <div className="notice notice--danger" role="alert">
            <p>{t("home.load_error")}</p>
            <button type="button" className="button button--secondary" onClick={reload}>
              {t("actions.retry")}
            </button>
          </div>
        ) : null}
        {state.status === "ready" ? (
          kind === "documents" ? <DocumentsList items={state.data.documents} /> : <TransactionsList items={state.data.transactions} />
        ) : null}
      </main>
    </div>
  );
}
