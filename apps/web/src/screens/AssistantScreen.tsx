import { useMemo } from "react";
import { currentBank } from "../bankChoice";
import { ChatPanel } from "../chat/ChatPanel";
import { BankMark } from "../components/Icon";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { useShell } from "../shell/ShellContext";
import { t, tList } from "../texts";
import { docValues } from "../sign/words";

/**
 * Помощник — отдельный раздел (docs/12, раздел 2): узкая центральная колонка разговора, как у трёх ИИ;
 * пока разговора нет — «Чем помочь?», крупное поле ввода со скрепкой и подсказки-«таблетки».
 * Разговор один на все разделы: вопрос из шапки или с главного экрана продолжает этот же разговор.
 */
export function AssistantScreen() {
  const { turns, busy, send, overview, bankChanged, takeDraft, pendingDraft } = useShell();
  const ready = overview.status === "ready" ? overview.data : null;

  // Подсказки из данных банка: документ на подписи, последнее списание; дальше — общие.
  const suggestions = useMemo(() => {
    const out: string[] = [];
    if (ready) {
      const waiting = ready.documents.find((d) => d.status === "AWAITING_SIGNATURE" || d.status === "DRAFT");
      if (waiting) out.push(t("chat.suggest.document", { ...docValues(waiting), doc_number: waiting.number }));
      const debit = ready.transactions.find((tr) => tr.direction === "debit");
      if (debit) out.push(t("chat.suggest.debit", { amount: formatMoney(debit.amount, debit.currency), date: formatDate(debit.booked_at) }));
    }
    // три подсказки — один ряд; четвёртая висела одна во втором ряду
    for (const s of tList("chat.suggestions")) if (out.length < 3) out.push(s);
    return out;
  }, [ready]);

  return (
    <div className="assistant-screen">
      <ChatPanel
        turns={turns}
        busy={busy}
        send={send}
        onBankChanged={bankChanged}
        suggestions={suggestions}
        draft={pendingDraft}
        takeDraft={takeDraft}
        intro={
          // Знак банка у заголовка, как значок у Claude; подзаголовка нет — «подписываете вы» сказано строкой под
          // полем (круг сравнения 2: пустой круг-заглушка и одна мысль дважды — лишнее)
          <header className="assistant-intro">
            <h1 className="assistant-intro__title">
              <BankMark bank={currentBank()} size={28} />
              {t("v2.assistant_title")}
            </h1>
          </header>
        }
      />
    </div>
  );
}
