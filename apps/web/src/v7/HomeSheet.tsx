import { Link } from "react-router";
import { orderName } from "../bankb/docs";
import { useOrderTitle } from "../bankb/orderTitle";
import { ATTACH_ACCEPT } from "../chat/Attachment";
import { docTitle } from "../components/docTitle";
import type { AccountWithBalance } from "../components/AccountsPanel";
import { Icon } from "../components/Icon";
import { BankText } from "../components/BankText";
import { Money } from "../components/Money";
import { dayOf } from "../components/TxList";
import { useNarrow } from "../components/useNarrow";
import type { Document, Transaction } from "../contracts/bank";
import { overdraftLimit } from "../bankCaps";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import type { SpendingReport } from "../contracts/bank_money";
import type { Period, SpokenMonth } from "../money/num";
import { OWN_MOVES } from "../sign/DocDetails";
import { mainMoney } from "../sign/money";
import { t, tList } from "../texts";
import { splitLegal } from "../v4/PaymentsScreen";
import type { Due } from "../v4/due";
import { Paper, PaperAmount, PaperCell, PaperCells, PaperEdge, PaperHead, PaperPlace, PaperStrip, PaperStripLink } from "./Paper";

interface Props {
  accounts: AccountWithBalance[];
  waiting: Document[];
  due: Due | null;
  today: string;
  onAsk: (text: string) => void;
  onDraft: (text: string) => void;
}

/**
 * Лист на столе: что помощник заметил по датам (бланк — документа в банке ещё нет), иначе документ, который ждёт подписи, иначе
 * остаток. У бланка места подписи нет: подписывать ещё нечего. Остальные ждущие бумаги — под листом.
 */
export function HomeSheet({ accounts, waiting, due, today, onAsk, onDraft }: Props) {
  const first = waiting[0];
  const main = accounts.find((a) => a.account.is_default) ?? accounts[0];
  const narrow = useNarrow();
  const order = useOrderTitle();
  return (
    <div className="home7-pile">
      {due ? (
        <Paper className="ph__lead" state="draft" data-enter="true">
          <PaperHead as="h2" title={order} note={t("v7.home.blank")} seed={due.id} />
          <PaperAmount className="ph__amount" amount={due.sum} currency={due.currency} />
          <PaperCells>
            {due.payee ? (
              <PaperCell label={t("v7.home.payee")} half size={narrow ? "text" : "name"}>
                {due.payee}
              </PaperCell>
            ) : null}
            {narrow ? null : (
              <PaperCell label={t("v7.home.until")} half size="name">
                <span className="num">{due.date}</span>
              </PaperCell>
            )}
            <PaperCell label={t("v7.home.what")} half={narrow && Boolean(due.payee)}>
              {narrow ? due.what : due.full}
            </PaperCell>
          </PaperCells>
          <PaperStrip className="ph__go" onClick={() => onAsk(due.ask)}>
            {t("v6.due.action")}
          </PaperStrip>
        </Paper>
      ) : first ? (
        <Paper className="ph__lead" data-enter="true">
          <PaperHead as="h2" title={docTitle(first)} date={formatDate(first.created_at)} />
          <PaperAmount className="ph__amount" amount={mainMoney(first)?.amount ?? "0"} currency={first.currency ?? "BYN"} />
          <PaperCells>
            {first.payee?.name && !OWN_MOVES.has(first.type ?? "") ? (
              <PaperCell label={t("v7.home.payee")} size="name">
                {splitLegal(first.payee.name).short}
              </PaperCell>
            ) : null}
            {!narrow && first.fields?.purpose ? (
              <PaperCell label={t("v7.home.what")}>
                <BankText value={first.fields.purpose} />
              </PaperCell>
            ) : null}
          </PaperCells>
          <PaperPlace flag print={printedBy(first)} />
          <PaperStripLink className="ph__go" to={signTo(first)}>
            {t("v6.home.open_sign")}
          </PaperStripLink>
        </Paper>
      ) : (
        <Paper className="ph__lead" data-enter="true">
          <PaperHead as="h2" title={t("v7.home.account")} note={balanceTitle(main)} date={formatDate(today)} seed={main?.account.id ?? ""} />
          {main?.balance ? <PaperAmount className="ph__amount" amount={main.balance.available} currency={main.balance.currency} name={`${t("v2.available")}: ${formatMoney(main.balance.available, main.balance.currency)}`} /> : null}
          <PaperStrip className="ph__go" onClick={() => onDraft(t("v2.action_ask.pay"))}>
            {t("v2.action.pay")}
          </PaperStrip>
        </Paper>
      )}
      {narrow ? null : <WaitingEdges waiting={waiting} due={due} each />}
    </div>
  );
}

/** Остальные ждущие бумаги: по одной (до двух, на компьютере) или одной строкой с числом — сколько бы их ни было. */
function WaitingEdges({ waiting, due, each = false }: { waiting: Document[]; due: Due | null; each?: boolean }) {
  const rest = due ? waiting : waiting.slice(1);
  const next = rest[0];
  if (!next) return null;
  if (each && rest.length === 2) {
    return rest.map((doc) => <PaperEdge key={doc.id} to={signTo(doc)} title={payeeOf(doc)} sub={t("v7.home.number_waits", { number: doc.number })} amount={sumOf(doc)} />);
  }
  return (
    <PaperEdge
      to={rest.length > 1 ? "/sign" : signTo(next)}
      title={rest.length > 1 ? t("v6.home.waiting_many", { count: String(rest.length) }) : payeeOf(next)}
      sub={rest.length > 1 ? t("v6.home.first_of", { payee: payeeOf(next), amount: sumOf(next) }) : t("v7.home.number_waits", { number: next.number })}
      amount={rest.length > 1 ? undefined : sumOf(next)}
    />
  );
}

/** Подготовил не помощник — говорим кто, печатными буквами: его рукой подписано только сделанное им. */
const printedBy = (doc: Document) => (doc.created_via && doc.created_via !== "agent" ? t(`sign.card.prepared_by.${doc.created_via}`) : undefined);
const signTo = (doc: Document) => `/sign?doc=${encodeURIComponent(doc.id)}`;
// перевод себе, обмен, депозит: получатель — сам человек, поэтому называем дело, а не его имя
const payeeOf = (doc: Document) => (OWN_MOVES.has(doc.type ?? "") ? orderName(doc) : doc.payee?.name ? splitLegal(doc.payee.name).short : t("v4.document"));
const sumOf = (doc: Document) => formatMoney(mainMoney(doc)?.amount ?? "0", doc.currency ?? "BYN");
const balanceTitle = (a?: AccountWithBalance) => (a?.balance && overdraftLimit(a.balance) ? t("bankb.account.with_overdraft") : t("v6.home.balance"));

/** Ровные строки: ждёт подписи (на телефоне), сколько на счёте — вход в банк, траты месяца, счёт по фото. */
export function HomeRows({ accounts, spend, spoken, onFile, skipBalance = false, waiting = [], due = null }: { accounts: AccountWithBalance[]; spend: SpendingReport | null; spoken: SpokenMonth; onFile: (file: File) => void; skipBalance?: boolean; waiting?: Document[]; due?: Due | null }) {
  const narrow = useNarrow();
  const main = accounts.find((a) => a.account.is_default) ?? accounts[0];
  // название месяца и ссылка — по самому отчёту: пока новый не пришёл, прежние числа не называются другим месяцем
  const period: Period = spend ? { from: spend.date_from, to: spend.date_to } : spoken;
  const month = tList("v2.months_in")[Number(period.from.slice(5, 7)) - 1] ?? "";
  const balance = main?.balance ? formatMoney(main.balance.available, main.balance.currency) : null;
  const go = <Icon name="chevron-right" size={18} />;
  return (
    <ul className={narrow ? "ph__rows home7-rows p7-scope" : "ph__rows home7-margin"}>
      {narrow && (due ? waiting : waiting.slice(1)).length ? (
        <li data-row="sign">
          <WaitingEdges waiting={waiting} due={due} />
        </li>
      ) : null}
      {balance && !skipBalance ? (
        <li data-row="balance">
          <Link className="p7-line ph__row" to="/bank">
            {/* на телефоне полное «Доступно с овердрафтом» заходило на соседа */}
            <span>{narrow && main?.balance && overdraftLimit(main.balance) ? t("v7.home.with_overdraft") : balanceTitle(main)}</span>
            <b className="amount" aria-label={`${t("v2.available")}: ${balance}`}>
              {balance}
            </b>
            {go}
          </Link>
        </li>
      ) : null}
      <li data-row="spend">
        <Link className="p7-line ph__row" to={`/analytics?from=${period.from}&to=${period.to}`}>
          <span>{t("v6.home.spend", { month })}</span>
          {spend ? <b className="amount">{formatMoney(spend.total, spend.currency ?? "BYN")}</b> : null}
          {go}
        </Link>
      </li>
      <li data-row="photo">
        <label className="p7-line ph__row">
          <input
            type="file"
            accept={ATTACH_ACCEPT}
            className="visually-hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) onFile(file);
            }}
          />
          <span>{t("v6.home.photo")}</span>
          <Icon name="camera" size={18} />
        </label>
      </li>
    </ul>
  );
}

/** Последние движения на полях компьютера: день, кто, сумма. Имена и суммы — из банка, порядок — его же. */
export function HomeMoves({ items }: { items: Transaction[] }) {
  if (!items.length) return null;
  return (
    <section className="p7-moves" aria-labelledby="p7-moves">
      <div className="p7-moves__head">
        <h2 id="p7-moves">{t("v7.home.moves")}</h2>
        <Link to="/statement">{t("v7.home.moves_all")}</Link>
      </div>
      <ul>
        {items.slice(0, 7).map((tr) => (
          <li key={tr.id} data-in={tr.direction === "credit" ? "true" : undefined}>
            <time className="num" dateTime={dayOf(tr.booked_at)}>
              {formatDate(tr.booked_at).slice(0, 5)}
            </time>
            <BankText value={tr.counterparty_name ? splitLegal(tr.counterparty_name).short : (tr.purpose ?? "")} />
            <Money amount={tr.amount} currency={tr.currency} direction={tr.direction === "credit" ? "in" : "out"} />
          </li>
        ))}
      </ul>
    </section>
  );
}
