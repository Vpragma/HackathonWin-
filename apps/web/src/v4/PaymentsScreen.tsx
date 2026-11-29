import { Link } from "react-router";
import type { Document } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { awaitingHuman } from "../components/BankRail";
import { docTitle } from "../components/docTitle";
import { Icon, type IconName } from "../components/Icon";
import { Money } from "../components/Money";
import { StatusBadge } from "../components/StatusBadge";
import { formatDate } from "../format/date";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";

/** Плитки быстрых платежей: каждая открывает разговор с начатой фразой — готовит помощник, подписываете вы. */
type QuickKey = "requisites" | "invoice" | "self" | "budget" | "salary";
const QUICK: { key: QuickKey; icon: IconName; tone: string }[] = [
  { key: "requisites", icon: "documents", tone: "suppliers" },
  { key: "invoice", icon: "camera", tone: "rent" },
  { key: "self", icon: "transfer", tone: "groceries" },
  { key: "budget", icon: "shield", tone: "taxes" },
  { key: "salary", icon: "statement", tone: "salary" },
];

/**
 * «Платежи и документы» по донорам (docs/17: ряд плиток «избранное», список с круглыми значками и подзаголовками):
 * сверху — что можно поручить помощнику, ниже — что ждёт подписи и что уже ушло в банк.
 */
export function PaymentsScreen() {
  const { overview, draft, reloadOverview } = useShell();
  const docs = overview.status === "ready" ? overview.data.documents : [];
  const waiting = awaitingHuman(docs);
  const recent = docs.filter((d) => !waiting.includes(d)).slice(0, 12);

  return (
    <div className="page4 pay4">
      <header className="page4__head">
        <h1 className="page4__title">{t("v4.nav.payments")}</h1>
      </header>

      <section aria-labelledby="pay4-quick">
        <h2 className="sect4" id="pay4-quick">
          {t("v4.pay.quick_title")}
        </h2>
        <ul className="quick4">
          {QUICK.map((q) => (
            <li key={q.key}>
              <button type="button" className="quick4__tile" onClick={() => draft(t(`v4.pay.quick_ask.${q.key}`))}>
                <span className="quick4__icon" data-tone={q.tone}>
                  <Icon name={q.icon} size={22} />
                </span>
                <span className="quick4__label">{t(`v4.pay.quick.${q.key}`)}</span>
              </button>
            </li>
          ))}
        </ul>
      </section>

      {overview.status === "error" ? (
        <div className="notice notice--danger" role="alert">
          <p>{t("home.load_error")}</p>
          <button type="button" className="button button--secondary" onClick={reloadOverview}>
            {t("actions.retry")}
          </button>
        </div>
      ) : null}

      {waiting.length ? (
        <section className="tile4" aria-labelledby="pay4-waiting">
          <header className="tile4__head">
            <h2 className="tile4__title" id="pay4-waiting">
              {t("v4.tabs.sign_long")}
            </h2>
            <span className="count-badge num">{waiting.length}</span>
          </header>
          <ul className="rows4">
            {waiting.map((d) => (
              <li key={d.id}>
                <DocRow doc={d} to={`/sign?doc=${encodeURIComponent(d.id)}`} tone="rent" icon="pen" />
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="tile4" aria-labelledby="pay4-recent">
        <header className="tile4__head">
          <h2 className="tile4__title" id="pay4-recent">
            {t("v4.pay.recent_title")}
          </h2>
        </header>
        {overview.status === "ready" && recent.length === 0 ? <p className="tile4__empty">{t("v4.pay.recent_none")}</p> : null}
        <ul className="rows4">
          {recent.map((d) => (
            <li key={d.id}>
              <DocRow doc={d} to={`/documents/${encodeURIComponent(d.id)}`} tone={d.status === "REJECTED" ? "danger" : "groceries"} icon={d.status === "REJECTED" ? "alert" : "documents"} />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function DocRow({ doc, to, tone, icon }: { doc: Document; to: string; tone: string; icon: IconName }) {
  return (
    <Link className="row4" to={to}>
      <span className="row4__icon" data-tone={tone}>
        <Icon name={icon} size={18} />
      </span>
      <span className="row4__text">
        <span className="row4__title">{doc.payee?.name ? <BankText value={doc.payee.name} /> : docTitle(doc)}</span>
        <span className="row4__sub num">
          № {doc.number} · {formatDate(doc.created_at)}
        </span>
      </span>
      <span className="row4__side">
        {doc.amount ? (
          <span className="row4__amount">
            <Money amount={doc.total_debit ?? doc.amount} currency={doc.currency ?? undefined} />
          </span>
        ) : null}
        <StatusBadge status={doc.status} />
      </span>
    </Link>
  );
}
