import { useMemo, type ReactNode } from "react";
import { Link } from "react-router";
import { ATTACH_ACCEPT } from "../chat/Attachment";
import { ChatPanel } from "../chat/ChatPanel";
import type { AccountWithBalance } from "../components/AccountsPanel";
import { awaitingHuman } from "../components/BankRail";
import type { Document } from "../contracts/bank";
import type { SpendingReport } from "../contracts/bank_money";
import { formatMoney } from "../format/money";
import { greetingKey, greetName } from "../home/Dashboard";
import { overdraftLimit } from "../bankCaps";
import { todayIso } from "../money/num";
import { useLoad } from "../money/useLoad";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { t, tList } from "../texts";
import { Art, type ArtName } from "./Art";
import { AssistantMark } from "./Brand";
import { useFace } from "./face";
import { splitLegal } from "./PaymentsScreen";

/**
 * Главный экран — помощник (docs/17-design-v4.md, «Продукт — ИИ-помощник», п. 1): его знак, приветствие и одна фраза о
 * главном, поле ввода и четыре плитки с предметами — то, что он видит в банке и готов сделать. Числа — из данных банка
 * на этом экране; подробности — в разделах. После первой реплики — разговор.
 */
export function AssistantHome() {
  const { session } = useSession();
  const { turns, busy, send, overview, bankChanged, takeDraft, pendingDraft, refreshKey } = useShell();
  const face = useFace();
  const ready = overview.status === "ready" ? overview.data : null;
  const today = todayIso();
  const monthStart = `${today.slice(0, 7)}-01`;
  const spending = useLoad((api, token) => api.money.spending(token, monthStart, today, "category"), [monthStart, today, refreshKey]);
  const suggestions = useMemo(() => tList("v4.chips"), []);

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
        intro={
          <header className="hello">
            <AssistantMark size={72} glow />
            <h1 className="hello__title">
              <span>{t(`v6.greeting.${greetingKey()}`)},</span> <span>{name}</span>
            </h1>
            <p className="hello__line">{ready ? t(`v6.face.${face.id}.${line}`, { count: String(waiting.length) }) : t(`v6.face.${face.id}.clear`)}</p>
          </header>
        }
        below={
          ready ? (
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
            art="document"
            title={waiting.length > 1 ? t("v6.home.waiting_many", { count: String(waiting.length) }) : t("v6.home.waiting")}
            value={formatMoney(first.total_debit ?? first.amount ?? "0", first.currency ?? "BYN")}
            sub={payee}
          />
        </Link>
      ) : (
        <Link className="otile" to="/sign">
          <Tile art="shield" title={t("v6.home.signed")} value="" sub={t("v6.home.signed_sub")} />
        </Link>
      )}
      {balance ? (
        <Link className="otile" to="/bank">
          <Tile art="coins" title={t(main?.balance && overdraftLimit(main.balance) ? "bankb.account.with_overdraft" : "v6.home.balance")} value={balance} label={`${t("v2.available")}: ${balance}`} />
        </Link>
      ) : null}
      <button type="button" className="otile" onClick={() => ask(t("v4.spend_ask", { month }))}>
        <Tile art="chart" title={t("v6.home.spend", { month })} value={spend ? formatMoney(spend.total, spend.currency ?? "BYN") : ""} />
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
        <Tile art="scan" title={t("v6.home.photo")} value="" sub={t("v6.home.photo_sub")} />
      </label>
    </section>
  );
}

function Tile({ art, title, value, sub, label }: { art: ArtName; title: string; value: string; sub?: string; label?: string }): ReactNode {
  return (
    <>
      <span className="otile__title">{title}</span>
      {value ? (
        <span className="otile__value num" aria-label={label}>
          {value}
        </span>
      ) : null}
      {sub ? <span className="otile__sub">{sub}</span> : null}
      <Art name={art} size={72} className="otile__art" />
    </>
  );
}
