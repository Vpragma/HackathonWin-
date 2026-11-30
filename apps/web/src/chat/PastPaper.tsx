import { useEffect, useRef, useState, type ReactNode } from "react";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import type { AgentResponse } from "../contracts/agent_response";
import { formatMoney, NBSP } from "../format/money";
import { OWN_MOVES } from "../sign/DocDetails";
import { mainMoney } from "../sign/money";
import { knownDocument } from "../sign/SignatureCard";
import { t, tAgent } from "../texts";

type Pending = NonNullable<AgentResponse["pending_action"]>;

/** Раз в столько строка прошлого листа перечитывает статус: карточка под ней продолжает спрашивать банк сама. */
const REFRESH_MS = 1500;

/**
 * Прошлый лист в ленте — строкой «№ 57 · Белмебельторг · 1 251,20 · подписан»: десять реплик читаются, а не листаются.
 * Карточка подписи остаётся живой под строкой и раскрывается нажатием. Пока человек вводит код, лист не сворачивается.
 */
export function PastPaper({ past, pending, children }: { past: boolean; pending: Pending; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [folded, setFolded] = useState(false);
  const [doc, setDoc] = useState(() => knownDocument(pending.document_id)?.doc ?? null);

  useEffect(() => {
    if (!past) {
      setFolded(false);
      return undefined;
    }
    const signing = box.current?.querySelector('input[autocomplete="one-time-code"]');
    setFolded(!signing);
    const read = () => setDoc(knownDocument(pending.document_id)?.doc ?? null);
    read();
    const timer = window.setInterval(read, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [past, pending.document_id]);

  return (
    <div className="past" data-folded={folded ? "true" : undefined}>
      {past ? (
        <button type="button" className="past__row p7-row" aria-expanded={!folded} onClick={() => setFolded((v) => !v)}>
          <span className="p7-row__t">
            <span className="p7-row__n">
              <BankText value={(OWN_MOVES.has(doc?.type ?? "") ? doc?.title : (doc?.payee?.name ?? doc?.title)) ?? t("v4.document")} />
            </span>
            <span className="p7-row__s">
              {`№${NBSP}${pending.document_number}`}
              {doc ? ` · ${tAgent(`doc_status.${doc.status}.label`).toLowerCase()}` : ""}
            </span>
          </span>
          {doc && mainMoney(doc) ? <span className="p7-row__a amount">{formatMoney(mainMoney(doc)!.amount, doc.currency ?? "BYN")}</span> : null}
          <Icon name="chevron-down" size={18} className="past__chev" />
        </button>
      ) : null}
      <div ref={box} className="past__card" hidden={folded}>
        {children}
      </div>
    </div>
  );
}
