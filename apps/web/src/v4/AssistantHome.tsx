import { useMemo, type ReactNode } from "react";
import { Link } from "react-router";
import { ATTACH_ACCEPT } from "../chat/Attachment";
import { ChatPanel } from "../chat/ChatPanel";
import type { AccountWithBalance } from "../components/AccountsPanel";
import { awaitingHuman } from "../components/BankRail";
import type { Document } from "../contracts/bank";
import type { SpendingReport } from "../contracts/bank_money";
import { formatMoney } from "../format/money";
import { greetingKey, greetName, useHomeExtras } from "../home/Dashboard";
import { overdraftLimit } from "../bankCaps";
import { todayIso } from "../money/num";
import { useLoad } from "../money/useLoad";
import { useSession } from "../session/SessionProvider";
import { useNarrow } from "../components/useNarrow";
import { useShell } from "../shell/ShellContext";
import { t, tList } from "../texts";
import { Icon } from "../components/Icon";
import { Duo, type DuoName } from "./Duo";
import { mainMoney } from "../sign/money";
import { AssistantMark } from "./Brand";
import { nearestDue, type Due } from "./due";
import { useFace } from "./face";
import { splitLegal } from "./PaymentsScreen";

/**
 * Главный экран — помощник (docs/17-design-v4.md, «Продукт — ИИ-помощник», п. 1): его знак, приветствие и одна фраза о
 * главном, поле ввода и четыре плитки с предметами — то, что он видит в банке и готов сделать. Числа — из данных банка
 * на этом экране; подробности — в разделах. После первой реплики — разговор.
 */
export function AssistantHome() {
  const { session } = useSession();
  const { turns, busy, send, overview, bankChanged, takeDraft, maxMessage, pendingDraft, refreshKey } = useShell();
  const face = useFace();
  const narrow = useNarrow();
  const ready = overview.status === "ready" ? overview.data : null;
  const today = todayIso();
  const monthStart = `${today.slice(0, 7)}-01`;
  const spending = useLoad((api, token) => api.money.spending(token, monthStart, today, "category"), [monthStart, today, refreshKey]);
  const suggestions = useMemo(() => tList("v4.chips"), []);
  const { obligations } = useHomeExtras(refreshKey);
  const due = nearestDue(obligations, today);

  if (!session) return null;
  const name = greetName(session.client.name, session.client.short_name);
  // платёж на паузе антимошенника — не «ждёт подписи»
  const waiting = ready ? awaitingHuman(ready.documents).filter((d) => !d.fraud_hold) : [];
  const line = waiting.length === 1 ? "one" : waiting.length > 1 ? "many" : "clear";

  return (
    <div className="home4" data-empty={turns.length ? undefined : "true"}>
      <ChatPanel
        turns={turns}
        busy={busy}
        send={send}
        onBankChanged={bankChanged}
        suggestions={suggestions}
        draft={pendingDraft}
        takeDraft={takeDraft}
        maxMessage={maxMessage}
        intro={
          <header className="hello">
            <AssistantMark size={72} glow />
            <h1 className="hello__title">
              <span>{t(`v6.greeting.${greetingKey()}`)},</span> <span>{name}</span>
            </h1>
            {narrow ? null : due ? (
              // то, что скажет только помощник: ближайший срок из календаря банка и действие в одно касание
              <p className="hello__line">
                {due.line}{" "}
                <button type="button" className="says__link" onClick={() => void send(due.ask)}>
                  {t("v6.due.action")}
                </button>
              </p>
            ) : (
              <p className="hello__line">{ready ? t(`v6.face.${face.id}.${line}`, { count: String(waiting.length) }) : t(`v6.face.${face.id}.clear`)}</p>
            )}
          </header>
        }
        below={
          ready && narrow ? (
            <PhoneHome
              accounts={ready.accounts}
              waiting={waiting}
              due={due}
              spend={spending.state.status === "ready" ? spending.state.data : null}
              monthIndex={Number(today.slice(5, 7)) - 1}
              onFile={(file) => void send("", undefined, file)}
              onAsk={(text) => void send(text)}
            />
          ) : ready ? (
            <HomeTiles
              accounts={ready.accounts}
              waiting={waiting}
              spend={spending.state.status === "ready" ? spending.state.data : null}
              monthIndex={Number(today.slice(5, 7)) - 1}
              onFile={(file) => void send("", undefined, file)}
            />
          ) : overview.status === "loading" ? (
            // места плиток заняты сразу: данные банка приходят и ничего не сдвигают
            <div className="otiles" aria-hidden="true">
              {[0, 1, 2, 3].map((i) => (
                <span key={i} className="otile otile--loading" />
              ))}
            </div>
          ) : null
        }
      />
    </div>
  );
}

/**
 * Главная на телефоне (запись человека 19:05: «на экране одно главное»): одна крупная карточка — то, что помощник заметил
 * по датам, иначе документ на подпись, иначе остаток, — и одна главная кнопка во всю ширину. Ниже — короткие строки.
 */
function PhoneHome({
  accounts,
  waiting,
  due,
  spend,
  monthIndex,
  onFile,
  onAsk,
}: {
  accounts: AccountWithBalance[];
  waiting: Document[];
  due: Due | null;
  spend: SpendingReport | null;
  monthIndex: number;
  onFile: (file: File) => void;
  onAsk: (text: string) => void;
}) {
  const { draft } = useShell();
  const first = waiting[0];
  const main = accounts.find((a) => a.account.is_default) ?? accounts[0];
  const month = tList("v2.months_in")[monthIndex] ?? "";
  const payee = first?.payee?.name ? splitLegal(first.payee.name).short : t("v4.document");
  const signTo = first ? `/sign?doc=${encodeURIComponent(first.id)}` : "/sign";
  const debit = first ? formatMoney(mainMoney(first)?.amount ?? "0", first.currency ?? "BYN") : "";
  const balance = main?.balance ? formatMoney(main.balance.available, main.balance.currency) : null;
  const balanceTitle = main?.balance && overdraftLimit(main.balance) ? t("bankb.account.with_overdraft") : t("v6.home.balance");
  const lead = due ? "due" : first ? "sign" : "balance";
  return (
    <section className="ph" aria-label={t("v4.sees_title")}>
      <div className="ph__lead">
        <p className="ph__label">{lead === "due" ? due?.label : lead === "sign" ? (waiting.length > 1 ? t("v6.home.waiting_first", { count: String(waiting.length) }) : t("v6.home.waiting")) : balanceTitle}</p>
        <p className="ph__amount num">{lead === "due" ? due?.amount : lead === "sign" ? debit : balance}</p>
        {lead === "due" ? <p className="ph__what">{due?.what}</p> : lead === "sign" ? <p className="ph__what">{payee}</p> : null}
        {lead === "due" ? (
          <button type="button" className="button ph__go" onClick={() => onAsk(due?.ask ?? "")}>
            {t("v6.due.action")}
          </button>
        ) : lead === "sign" ? (
          <Link className="button ph__go" to={signTo}>
            {t("v6.home.open_sign")}
          </Link>
        ) : (
          <button type="button" className="button ph__go" onClick={() => draft(t("v2.action_ask.pay"))}>
            {t("v2.action.pay")}
          </button>
        )}
      </div>
      <ul className="ph__rows">
        {lead !== "sign" && first ? (
          <li>
            <Link className="ph__row" to={signTo}>
              <span className="row__badge">
                <Duo name="document" size={22} />
              </span>
              <span className="ph__row-text">
                <span className="ph__row-title">{waiting.length > 1 ? t("v6.home.waiting_many", { count: String(waiting.length) }) : t("v6.home.waiting")}</span>
                <span className="ph__row-sub">{waiting.length > 1 ? t("v6.home.first_of", { payee, amount: debit }) : payee}</span>
              </span>
              {waiting.length > 1 ? <Icon name="chevron-right" size={18} /> : <span className="ph__row-sum num">{debit}</span>}
            </Link>
          </li>
        ) : null}
        {lead !== "balance" && balance ? (
          <li>
            <Link className="ph__row" to="/bank">
              <span className="row__badge">
                <Duo name="wallet" size={22} />
              </span>
              <span className="ph__row-text">
                <span className="ph__row-title">{balanceTitle}</span>
              </span>
              <span className="ph__row-sum num" aria-label={`${t("v2.available")}: ${balance}`}>
                {balance}
              </span>
            </Link>
          </li>
        ) : null}
        <li>
          <button type="button" className="ph__row" onClick={() => onAsk(t("v4.spend_ask", { month }))}>
            <span className="row__badge">
              <Duo name="chart" size={22} />
            </span>
            <span className="ph__row-text">
              <span className="ph__row-title">{t("v6.home.spend", { month })}</span>
            </span>
            <span className="ph__row-sum num">{spend ? formatMoney(spend.total, spend.currency ?? "BYN") : ""}</span>
          </button>
        </li>
        <li>
          <label className="ph__row">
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
            <span className="row__badge">
              <Duo name="scan" size={22} />
            </span>
            <span className="ph__row-text">
              <span className="ph__row-title">{t("v6.home.photo_row")}</span>
            </span>
            <Icon name="chevron-right" size={18} />
          </label>
        </li>
      </ul>
    </section>
  );
}

/** Четыре плитки с предметами (образец «Город»): что ждёт подписи, сколько на счёте, куда ушли деньги, счёт по фото. */
function HomeTiles({
  accounts,
  waiting,
  spend,
  monthIndex,
  onFile,
}: {
  accounts: AccountWithBalance[];
  waiting: Document[];
  spend: SpendingReport | null;
  monthIndex: number;
  onFile: (file: File) => void;
}) {
  const { ask } = useShell();
  const first = waiting[0];
  const main = accounts.find((a) => a.account.is_default) ?? accounts[0];
  const month = tList("v2.months_in")[monthIndex] ?? "";
  const payee = first?.payee?.name ? splitLegal(first.payee.name).short : t("v4.document");
  const balance = main?.balance ? formatMoney(main.balance.available, main.balance.currency) : null;

  return (
    <section className="otiles" aria-label={t("v4.sees_title")}>
      {first ? (
        <Link className="otile" data-main="true" to={`/sign?doc=${encodeURIComponent(first.id)}`}>
          <Tile
            duo="document"
            title={waiting.length > 1 ? t("v6.home.waiting_many", { count: String(waiting.length) }) : t("v6.home.waiting")}
            value={formatMoney(mainMoney(first)?.amount ?? "0", first.currency ?? "BYN")}
            sub={waiting.length > 1 ? t("v6.home.first_payee", { payee }) : payee}
          />
        </Link>
      ) : (
        <Link className="otile" to="/sign">
          <Tile duo="shield" title={t("v6.home.signed")} value="" sub={t("v6.home.signed_sub")} />
        </Link>
      )}
      {balance ? (
        <Link className="otile" to="/bank">
          <Tile duo="wallet" title={t(main?.balance && overdraftLimit(main.balance) ? "bankb.account.with_overdraft" : "v6.home.balance")} value={balance} label={`${t("v2.available")}: ${balance}`} />
        </Link>
      ) : null}
      <button type="button" className="otile" onClick={() => ask(t("v4.spend_ask", { month }))}>
        <Tile duo="chart" title={t("v6.home.spend", { month })} value={spend ? formatMoney(spend.total, spend.currency ?? "BYN") : ""} />
      </button>
      <label className="otile">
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
        <Tile duo="scan" title={t("v6.home.photo")} value="" sub={t("v6.home.photo_sub")} />
      </label>
    </section>
  );
}

function Tile({ duo, title, value, sub, label }: { duo: DuoName; title: string; value: string; sub?: string; label?: string }): ReactNode {
  return (
    <>
      <Duo name={duo} size={26} className="otile__duo" />
      <span className="otile__title">{title}</span>
      {value ? (
        <span className="otile__value num" aria-label={label}>
          {value}
        </span>
      ) : null}
      {sub ? <span className="otile__sub">{sub}</span> : null}
    </>
  );
}
