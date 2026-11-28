import { DocumentsList } from "../components/DocumentsList";
import { TxList } from "../components/TxList";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";

/** Платежи и документы: все документы клиента, ждущие подписи — первыми. */
export function DocumentsScreen() {
  return <ListPage kind="documents" />;
}

/** Выписка по основному счёту: операции группами по дням, с категориями. */
export function StatementScreen() {
  return <ListPage kind="statement" />;
}

function ListPage({ kind }: { kind: "documents" | "statement" }) {
  const { overview, reloadOverview } = useShell();
  return (
    <div className="page">
      <main className="page__main page__main--list">
        <h1 className="page__title">{kind === "documents" ? t("nav.payments_documents") : t("nav.statement")}</h1>
        {overview.status === "loading" ? (
          <div className="card skeleton-card" role="status" aria-label={t("home.loading")}>
            <span className="skeleton skeleton--line" />
            <span className="skeleton skeleton--line" />
            <span className="skeleton skeleton--line skeleton--short" />
          </div>
        ) : null}
        {overview.status === "error" ? (
          <div className="notice notice--danger" role="alert">
            <p>{t("home.load_error")}</p>
            <button type="button" className="button button--secondary" onClick={reloadOverview}>
              {t("actions.retry")}
            </button>
          </div>
        ) : null}
        {overview.status === "ready" ? (
          kind === "documents" ? (
            <DocumentsList items={overview.data.documents} />
          ) : (
            <section className="card" aria-labelledby="statement-title">
              <h2 id="statement-title" className="card__title">
                {t("home.transactions_title")}
              </h2>
              <TxList items={overview.data.transactions} />
            </section>
          )
        ) : null}
      </main>
    </div>
  );
}
