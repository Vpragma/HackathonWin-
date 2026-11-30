import { useMemo } from "react";
import { Link } from "react-router";
import { ChatPanel } from "../chat/ChatPanel";
import type { Document } from "../contracts/bank";
import type { AccountWithBalance } from "../components/AccountsPanel";
import type { SpendingReport } from "../contracts/bank_money";
import { awaitingHuman } from "../components/BankRail";
import { formatMoney } from "../format/money";
import { greetName } from "../home/Dashboard";
import { HeroMoney, QuickActions } from "../home/Widgets";
import { useLoad } from "../money/useLoad";
import { overdraftLimit } from "../bankCaps";
import { todayIso } from "../money/num";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { t, tList } from "../texts";
import { AssistantMark } from "./Brand";
import { AssistantSays } from "./AssistantSays";
import { splitLegal } from "./PaymentsScreen";

/**
 * Главный экран — помощник (docs/17-design-v4.md, «Продукт — ИИ-помощник», п. 1): приветствие, поле ввода и то, что
 * помощник видит в банке, — его словами (круг 4 проверки вида: «помощник на экране ничего не говорит и ничего не
 * сделал»; банковские карточки на главной читались как «банк с чат-ботом»). Числа — из данных банка на этом экране;
 * подробности — во вкладке «Банк». После первой реплики — разговор.
 */
export function AssistantHome() {
  const { session } = useSession();
  const { turns, busy, send, overview, bankChanged, takeDraft, pendingDraft, refreshKey, draft } = useShell();
  const ready = overview.status === "ready" ? overview.data : null;
  const today = todayIso();
  const monthStart = `${today.slice(0, 7)}-01`;
  const spending = useLoad((api, token) => api.money.spending(token, monthStart, today, "category"), [monthStart, today, refreshKey]);

  // Подсказки — что помощник умеет сделать; то, что он видит, — в его сводке ниже (без повторов)
  const suggestions = useMemo(() => tList("v4.chips"), []);

  if (!session) return null;
  const name = greetName(session.client.name, session.client.short_name);
  const hour = new Date().getHours();
  const part = hour < 5 ? "night" : hour < 12 ? "morning" : hour < 18 ? "day" : "evening";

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
        intro={
          <header className="hello">
            <AssistantMark size={56} />
            <h1 className="hello__title">{t(`dash.greeting.${part}`, { name })}</h1>
          </header>
        }
        below={
          ready ? (
            <>
              <Briefing
                accounts={ready.accounts}
                documents={ready.documents}
                spend={spending.state.status === "ready" ? spending.state.data : null}
                monthIndex={Number(today.slice(5, 7)) - 1}
              />
              {/* круглые действия со значками — что поручить помощнику (круг 6: «у образца 4 круглые кнопки со значками») */}
              <div className="home4__actions">
                <QuickActions onDraft={draft} onFile={(file) => void send("", undefined, file)} />
              </div>
            </>
          ) : null
        }
      />
    </div>
  );
}

/** Сводка помощника: что ждёт подписи, сколько на счёте, сколько потрачено за месяц — и что с этим сделать. */
function Briefing({ accounts, documents, spend, monthIndex }: { accounts: AccountWithBalance[]; documents: Document[]; spend: SpendingReport | null; monthIndex: number }) {
  const { ask } = useShell();
  const waiting = awaitingHuman(documents).filter((d) => !d.fraud_hold); // платёж на паузе антимошенника — не «ждёт подписи»
  const first = waiting[0];
  const main = accounts.find((a) => a.account.is_default) ?? accounts[0];
  const month = tList("v2.months_in")[monthIndex] ?? "";
  const balance = main?.balance ? formatMoney(main.balance.available, main.balance.currency) : null;
  const payee = first?.payee?.name ? splitLegal(first.payee.name).short : t("v4.document");
  const firstAmount = first ? formatMoney(first.total_debit ?? first.amount ?? "0", first.currency ?? "BYN") : "";

  return (
    <AssistantSays
      label={t("v4.sees_title")}
      actions={
        <>
          {first ? (
            <Link className="chip chip--strong" to={`/sign?doc=${encodeURIComponent(first.id)}`}>
              {t("v4.brief.open")}
            </Link>
          ) : null}
          <button type="button" className="chip" onClick={() => ask(t("v4.spend_ask", { month }))}>
            {t("v4.brief.spend_ask")}
          </button>
        </>
      }
    >
      <dl className="brief">
        {main?.balance ? (
          <div className="brief__row brief__row--main">
            <dt>{t(overdraftLimit(main.balance) ? "bankb.account.with_overdraft" : "v4.brief.row_balance")}</dt>
            <dd className="says__big" aria-label={`${t("v2.available")}: ${balance}`}>
              <HeroMoney amount={main.balance.available} currency={main.balance.currency} />
            </dd>
          </div>
        ) : null}
        <div className="brief__row">
          <dt>{first ? t(waiting.length > 1 ? "v4.brief.row_waiting_many" : "v4.brief.row_waiting", { payee, count: String(waiting.length) }) : t("v4.brief.nothing")}</dt>
          {first ? <dd className="num">{firstAmount}</dd> : null}
        </div>
        {spend ? (
          <div className="brief__row">
            <dt>{t("v4.brief.row_spend", { month })}</dt>
            <dd className="num">{formatMoney(spend.total, spend.currency ?? "BYN")}</dd>
          </div>
        ) : null}
      </dl>
    </AssistantSays>
  );
}
