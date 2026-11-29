import { useMemo } from "react";
import { Link } from "react-router";
import { ChatPanel } from "../chat/ChatPanel";
import type { Document } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { awaitingHuman } from "../components/BankRail";
import { Icon } from "../components/Icon";
import { Money } from "../components/Money";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { greetName } from "../home/Dashboard";
import { HeroBalance, HeroMoney, QuickActions } from "../home/Widgets";
import type { SpendingReport } from "../contracts/bank_money";
import { categoryKey, categoryLabel } from "../format/category";
import { useLoad } from "../money/useLoad";
import { todayIso } from "../money/num";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { t, tList } from "../texts";
import { AssistantMark } from "./Brand";

/**
 * Главный экран — помощник (docs/17-design-v4.md, «Продукт — ИИ-помощник», п. 1): открыл продукт — видишь
 * приветствие помощника, поле ввода и то, что он видит в банке, карточками под полем. После первой реплики —
 * разговор; карточка подписи и «Похоже на обман» появляются внутри разговора.
 */
export function AssistantHome() {
  const { session } = useSession();
  const { turns, busy, send, overview, bankChanged, takeDraft, pendingDraft, draft, refreshKey, ask } = useShell();
  const ready = overview.status === "ready" ? overview.data : null;
  const today = todayIso();
  const monthStart = `${today.slice(0, 7)}-01`;
  const spending = useLoad((api, token) => api.money.spending(token, monthStart, today, "category"), [monthStart, today, refreshKey]);

  const suggestions = useMemo(() => {
    const out: string[] = [];
    if (ready) {
      const waiting = awaitingHuman(ready.documents)[0];
      if (waiting) out.push(t("chat.suggest.document", { doc_number: waiting.number }));
      const debit = ready.transactions.find((tr) => tr.direction === "debit");
      if (debit) out.push(t("chat.suggest.debit", { amount: formatMoney(debit.amount, debit.currency), date: formatDate(debit.booked_at) }));
    }
    for (const s of tList("chat.suggestions")) if (out.length < 3) out.push(s);
    return out;
  }, [ready]);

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
            <AssistantMark size={64} glow />
            <h1 className="hello__title">{t(`dash.greeting.${part}`, { name })}</h1>
            <p className="hello__sub">{t("v4.hello_sub")}</p>
          </header>
        }
        below={
          ready ? (
            <section className="sees" aria-labelledby="sees-title">
              <h2 className="sees__title" id="sees-title">
                {t("v4.sees_title")}
              </h2>
              <div className="sees__grid">
                <div className="sees__balance">
                  <HeroBalance accounts={ready.accounts} />
                  <QuickActions onDraft={draft} onFile={(file) => void send("", undefined, file)} />
                </div>
                <SignCard documents={ready.documents} />
                <SpendCard report={spending.state.status === "ready" ? spending.state.data : null} monthIndex={Number(today.slice(5, 7)) - 1} onAsk={ask} />
              </div>
            </section>
          ) : null
        }
      />
    </div>
  );
}

/** «Ждут подписи» карточкой под полем: здесь нужен человек — счётчик тёплым цветом, строки документов. */
function SignCard({ documents }: { documents: Document[] }) {
  const waiting = awaitingHuman(documents);
  return (
    <section className="tile4 signcard" aria-labelledby="signcard-title">
      <header className="tile4__head">
        <h3 className="tile4__title" id="signcard-title">
          <Link to="/sign">{t("v4.tabs.sign_long")}</Link>
        </h3>
        {waiting.length ? <span className="count-badge num">{waiting.length}</span> : null}
        <Link className="tile4__more" to="/sign" aria-label={t("v4.open_sign")}>
          <Icon name="chevron-right" size={18} />
        </Link>
      </header>
      {waiting.length === 0 ? <p className="tile4__empty">{t("v4.sign_none")}</p> : null}
      <ul className="rows4">
        {waiting.slice(0, 3).map((d) => (
          <li key={d.id}>
            <Link className="row4" to={`/sign?doc=${encodeURIComponent(d.id)}`}>
              <span className="row4__icon" data-tone="rent">
                <Icon name="pen" size={18} />
              </span>
              <span className="row4__text">
                <span className="row4__title">{d.payee?.name ? <BankText value={d.payee.name} /> : d.title || t("v4.document")}</span>
                <span className="row4__sub num">№ {d.number}</span>
              </span>
              {d.amount ? (
                <span className="row4__amount">
                  <Money amount={d.total_debit ?? d.amount} currency={d.currency ?? undefined} />
                </span>
              ) : null}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Траты месяца: число, полоса долей одной гаммой категорий и вопрос помощнику — без мини-графика в углу. */
function SpendCard({ report, monthIndex, onAsk }: { report: SpendingReport | null; monthIndex: number; onAsk: (text: string) => void }) {
  const month = tList("v2.months_in")[monthIndex] ?? "";
  const groups = (report?.groups ?? []).filter((g) => Number(g.share_percent) > 0).slice(0, 4);
  return (
    <section className="tile4 spend4" aria-labelledby="spend4-title">
      <header className="tile4__head">
        <h3 className="tile4__title" id="spend4-title">
          <Link to="/analytics">{t("v4.spend_title", { month })}</Link>
        </h3>
        <Link className="tile4__more" to="/analytics" aria-label={t("v4.nav.analytics")}>
          <Icon name="chevron-right" size={18} />
        </Link>
      </header>
      {report ? <HeroMoney amount={report.total} currency={report.currency ?? "BYN"} className="spend4__total" /> : <span className="skeleton skeleton--line" />}
      {groups.length ? (
        <>
          <div className="spend4__bar" aria-hidden="true">
            {groups.map((g) => (
              <span key={g.key} className="spend4__part" data-cat={categoryKey(g.key)} style={{ flexGrow: Number(g.share_percent) }} />
            ))}
          </div>
          <ul className="spend4__legend">
            {groups.slice(0, 3).map((g) => (
              <li key={g.key}>
                <span className="spend4__dot" data-cat={categoryKey(g.key)} aria-hidden="true" />
                {categoryLabel(categoryKey(g.key))}
              </li>
            ))}
          </ul>
        </>
      ) : null}
      <button type="button" className="spend4__ask" onClick={() => onAsk(t("v4.spend_ask", { month }))}>
        {t("v4.spend_ask_label")}
      </button>
    </section>
  );
}
