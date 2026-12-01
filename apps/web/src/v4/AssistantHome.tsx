import { useMemo } from "react";
import { ChatPanel } from "../chat/ChatPanel";
import { awaitingHuman } from "../components/BankRail";
import { greetingKey, greetName, useHomeExtras } from "../home/Dashboard";
import { dayOf } from "../components/TxList";
import { todayIso } from "../money/num";
import { loadTalkSpending } from "../money/talkMonth";
import { useLoad } from "../money/useLoad";
import { useSession } from "../session/SessionProvider";
import { useNarrow } from "../components/useNarrow";
import { useShell } from "../shell/ShellContext";
import { t, tList } from "../texts";
import { HomeMoves, HomeRows, HomeSheet } from "../v7/HomeSheet";
import { Paper } from "../v7/Paper";
import { nearestDue } from "./due";
import { useFace } from "./face";

/**
 * Главный экран — стол Писаря (вид v7): одна его фраза, под ней (на компьютере — рядом) один лист: срок по календарю, документ на
 * подпись или остаток; остальные бумаги — краем под листом. Числа — из данных банка. После первой реплики — разговор.
 */
export function AssistantHome() {
  const { session } = useSession();
  const { turns, busy, send, draft, overview, bankChanged, takeDraft, maxMessage, pendingDraft, refreshKey } = useShell();
  const face = useFace();
  const narrow = useNarrow();
  const ready = overview.status === "ready" ? overview.data : null;
  const today = todayIso();
  // в текущем месяце операций ещё нет — речь о прошлом; без списка операций о месяце не гадаем
  const days = ready ? ready.transactions.map((tr) => dayOf(tr.booked_at)) : null;
  const daysKey = days?.join();
  const spending = useLoad(async (api, token) => (days ? loadTalkSpending(api, token, today, days) : null), [today, daysKey, refreshKey]);
  const suggestions = useMemo(() => tList("v4.chips"), []);
  const { obligations } = useHomeExtras(refreshKey);
  const due = nearestDue(obligations, today);

  if (!session) return null;
  const name = greetName(session.client.name, session.client.short_name);
  // платёж на паузе антимошенника — не «ждёт подписи»
  const waiting = ready ? awaitingHuman(ready.documents).filter((d) => !d.fraud_hold) : [];
  const spend = spending.state.status === "ready" ? spending.state.data : null;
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
          <header className="p7-hello">
            <h1 className="p7-voice">{due ? due.voice : ready ? t(`v6.face.${face.id}.${line}`, { count: String(waiting.length) }) : t("v7.home.hello", { greeting: t(`v6.greeting.${greetingKey()}`), name })}</h1>
            {narrow || !ready ? null : (
              <div className="p7-margin">
                <HomeRows accounts={ready.accounts} spend={spend} today={today} days={days ?? []} onFile={(file) => void send("", undefined, file)} />
                <HomeMoves items={ready.transactions} />
              </div>
            )}
          </header>
        }
        below={
          ready ? (
            <div className="home7 ph" data-lead={due ? "due" : waiting.length ? "sign" : "balance"} role="group" aria-label={t("v4.sees_title")}>
              <HomeSheet accounts={ready.accounts} waiting={waiting} due={due} today={today} onAsk={(text) => void send(text)} onDraft={draft} />
              {narrow ? <HomeRows accounts={ready.accounts} spend={spend} today={today} days={days ?? []} onFile={(file) => void send("", undefined, file)} skipBalance={!due && !waiting.length} waiting={waiting} due={due} /> : null}
            </div>
          ) : overview.status === "loading" ? (
            // место листа занято сразу: данные банка приходят и ничего не сдвигают
            <div className="home7" aria-hidden="true">
              <Paper plain className="home7-blank" state="draft" />
            </div>
          ) : null
        }
      />
    </div>
  );
}
