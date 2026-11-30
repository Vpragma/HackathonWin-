import { Link } from "react-router";
import { hasFeature } from "../bankCaps";
import { awaitingHuman } from "../components/BankRail";
import { BankText } from "../components/BankText";
import { docTitle } from "../components/docTitle";
import { Money } from "../components/Money";
import { StatusBadge } from "../components/StatusBadge";
import type { Document } from "../contracts/bank";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { monthLabel } from "../money/parts";
import { useShell } from "../shell/ShellContext";
import { t, type TextKey } from "../texts";
import { orderName } from "./docs";
import { Block, LoadError, Page, Waiting } from "./parts";
import { useBankCaps } from "./useBankCaps";

/** Что поручить помощнику: вид документа называет банк, есть ли он — по возможностям банка. */
const NEW: { type: string; needs: string; ask: TextKey }[] = [
  { type: "payment_order", needs: "payments", ask: "bankb.orders.ask.payment_order" },
  { type: "budget_payment", needs: "budget", ask: "bankb.orders.ask.budget_payment" },
  { type: "salary", needs: "salary", ask: "bankb.orders.ask.salary" },
  { type: "own_transfer", needs: "payments", ask: "bankb.orders.ask.own_transfer" },
];

/**
 * «Инструкции» — документы второго банка: ждущие подписи сверху, остальные по месяцам, как и нумерует этот банк (год,
 * месяц, порядковый номер). Название, номер и код назначения — из данных банка.
 */
export function OrdersScreen() {
  const { overview, reloadOverview, draft } = useShell();
  const caps = useBankCaps();
  const docs = overview.status === "ready" ? overview.data.documents : [];
  const waiting = awaitingHuman(docs);
  const months = byMonth(docs.filter((d) => !waiting.includes(d)));
  const fresh = NEW.filter((n) => hasFeature(caps, n.needs) && caps?.documents[n.type]);

  return (
    <Page title={t("bankb.nav.orders")}>
      {fresh.length ? (
        <ul className="bb-new" aria-label={t("v4.pay.quick_title")} data-scroll-x>
          {fresh.map((n) => (
            <li key={n.type}>
              <button type="button" className="chip" onClick={() => draft(t(n.ask))}>
                {caps?.documents[n.type]}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {overview.status === "loading" ? <Waiting /> : null}
      {overview.status === "error" ? <LoadError onRetry={reloadOverview} /> : null}
      {waiting.length ? (
        <Block title={t("v4.tabs.sign_long")} aside={<span className="count-badge num">{waiting.length}</span>}>
          <Orders items={waiting} />
        </Block>
      ) : null}
      {months.map((m) => (
        <Block key={m.month} title={monthLabel(m.month)}>
          <Orders items={m.items} />
        </Block>
      ))}
      {overview.status === "ready" && docs.length === 0 ? <p className="bb-empty">{t("v4.pay.recent_none")}</p> : null}
    </Page>
  );
}

/** Документы по месяцам создания, новые первыми. */
export function byMonth(docs: Document[]): { month: string; items: Document[] }[] {
  const out: { month: string; items: Document[] }[] = [];
  for (const d of [...docs].sort((a, b) => b.created_at.localeCompare(a.created_at))) {
    const month = d.created_at.slice(0, 7);
    const last = out[out.length - 1];
    if (last?.month === month) last.items.push(d);
    else out.push({ month, items: [d] });
  }
  return out;
}

function Orders({ items }: { items: Document[] }) {
  return (
    <ul className="bb-orders">
      {items.map((d) => {
        const code = d.fields?.purpose_code;
        return (
          <li key={d.id}>
            <Link className="bb-order" to={`/documents/${encodeURIComponent(d.id)}`}>
              <span className="bb-order__text">
                <span className="bb-order__name">
                  <BankText value={orderName(d)} />
                </span>
                <span className="bb-order__title num">{docTitle(d)}</span>
              </span>
              <span className="bb-order__code">{code ? <CodeLabel code={code} title={d.details?.purpose_code_title} /> : null}</span>
              <span className="bb-order__state">
                <StatusBadge status={d.status} />
                <span className="bb-order__date num">{formatDate(d.created_at)}</span>
              </span>
              <span className="bb-order__sum">
                {d.amount ? <Money amount={d.amount} currency={d.currency ?? undefined} /> : null}
                {d.fee && !/^0+(\.0+)?$/.test(d.fee) ? <span className="bb-order__fee num">{t("bankb.orders.fee", { fee: formatMoney(d.fee) })}</span> : null}
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

/** «2305 Аренда» — код назначения, как его записал банк. */
function CodeLabel({ code, title }: { code: string; title: unknown }) {
  return (
    <>
      <span className="num">{code}</span> {typeof title === "string" ? <BankText value={title} /> : null}
    </>
  );
}
