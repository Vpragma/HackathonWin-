import { useState } from "react";
import { bankName, type BankId } from "../bankChoice";
import { ownDocumentName } from "../bankb/look";
import { BankText } from "../components/BankText";
import { StatusBadge } from "../components/StatusBadge";
import type { AgentResponse } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { formatMoney } from "../format/money";
import { detailRows } from "../sign/DocDetails";
import { hasText, t } from "../texts";
import type { Side } from "./client";
import { plural } from "./differences";
import type { SideState } from "./useTwoBanks";
import { BankSign } from "../v7/marks";
import { WireView, type Pick } from "./Wire";

/** Один банк на экране «Два банка»: кто вошёл, ответ помощника, документ и как помощник спросил банк. */
export function SidePanel({ bank, side, state, known, pick, onPick }: { bank: BankId; side: Side | null; state: SideState; known?: string; pick: Pick | null; onPick: (p: Pick) => void }) {
  // формат банка виден и тогда, когда к банку за ответом не ходили: его называет отчёт помощника
  const api = (state.phase === "done" ? state.wire?.api : undefined) ?? known;
  return (
    <section className="tb-side p7-scope" data-bank={bank} aria-label={bankName(bank)} aria-busy={state.phase === "busy"}>
      <header className="tb-side__head">
        <span className="tb-sign" data-bank={bank}>
          <BankSign bank={bank} size={26} />
        </span>
        <div className="tb-side__who">
          <h2>{bankName(bank)}</h2>
          <p>{side ? <BankText value={side.client} /> : t("twobanks.entering")}</p>
        </div>
        {api ? <code className="tb-side__api">{api}</code> : null}
      </header>
      {state.phase === "busy" ? (
        <div className="tb-wait" role="status">
          <p>{state.step || t("twobanks.thinking")}</p>
          <span className="skeleton skeleton--line" />
          <span className="skeleton skeleton--line skeleton--short" />
        </div>
      ) : null}
      {state.phase === "error" ? (
        <p className="tb-error" role="alert">
          {state.text}
        </p>
      ) : null}
      {state.phase === "done" ? (
        <>
          <Answer key={state.answer.trace_id} answer={state.answer} short={state.doc !== null} />
          {state.doc ? <DocumentCard doc={state.doc} bank={bank} /> : null}
          <section className="tb-how" aria-label={t("twobanks.wire.title")}>
            <h3 className="tb-how__title">
              {t("twobanks.wire.title")}
              {state.wire?.exchanges.length ? <span className="tb-how__count num">{t(`twobanks.wire.count.${plural(state.wire.exchanges.length)}`, { count: String(state.wire.exchanges.length) })}</span> : null}
            </h3>
            {state.wire ? <WireView wire={state.wire} pick={pick} onPick={onPick} /> : <p className="tb-empty">{t("twobanks.wire.none")}</p>}
          </section>
        </>
      ) : null}
    </section>
  );
}

interface Piece {
  text: string;
  fact: boolean;
}

/** Ответ строками: что помощник написал с новой строки, то и на экране с новой строки. Числа-факты — отдельно. */
export function answerLines(answer: AgentResponse): Piece[][] {
  const refused = answer.kind === "refusal" && answer.refusal ? answer.refusal.text : null;
  const parts = refused ? [{ text: refused }] : answer.summary_parts?.length ? answer.summary_parts : [{ text: answer.summary }];
  const lines: Piece[][] = [[]];
  for (const part of parts) {
    const fact = Boolean((part as { fact_id?: string | null }).fact_id);
    (part.text ?? "").split("\n").forEach((text, i) => {
      if (i > 0) lines.push([]);
      if (text) lines[lines.length - 1].push({ text, fact });
    });
  }
  // отказ банка: что случилось — и почему, числами банка
  const why = answer.kind === "error" ? answer.error?.why : null;
  if (why && !answer.summary.includes(why)) lines.push([{ text: why, fact: false }]);
  return lines.filter((x) => x.length > 0);
}

/** Ответ помощника. Рядом с документом — первая строка: остальное в нём самом и по кнопке. */
function Answer({ answer, short }: { answer: AgentResponse; short: boolean }) {
  const [all, setAll] = useState(false);
  const lines = answerLines(answer);
  const shown = short && !all ? lines.slice(0, 1) : lines;
  const options = answer.kind === "clarification" ? (answer.options ?? []) : [];
  return (
    <div className="tb-answer">
      {shown.map((line, n) => (
        <p key={n} className="tb-answer__text">
          {line.map((p, i) =>
            p.fact ? (
              <strong key={i} className="num">
                {p.text}
              </strong>
            ) : (
              <BankText key={i} value={p.text} />
            ),
          )}
          {shown.length < lines.length ? (
            <>
              {" "}
              <button type="button" className="tb-more" onClick={() => setAll(true)}>
                {t("v4.more")}
              </button>
            </>
          ) : null}
        </p>
      ))}
      {options.length ? (
        <ul className="tb-answer__options">
          {options.slice(0, 4).map((o) => (
            <li key={o.id}>
              <BankText value={o.label} />
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** Название документа в этом банке: банк называет сам — из его данных, иначе из общих текстов. */
export function documentName(doc: Document, bank: BankId): string {
  const key = `sign.doc_types.${doc.type ?? "other"}`;
  return ownDocumentName(doc, bank) ?? (hasText(key) ? t(key) : t("sign.doc_types.other"));
}

const isZero = (amount: string | null | undefined): boolean => !amount || /^0+(\.0+)?$/.test(amount);

/** Документ, который помощник подготовил в этом банке: поля — из банка по номеру. Подписи здесь нет. */
function DocumentCard({ doc, bank }: { doc: Document; bank: BankId }) {
  const title = documentName(doc, bank);
  const code = doc.fields?.purpose_code;
  return (
    <article className="tb-doc" aria-label={`${title} № ${doc.number}`}>
      <header className="tb-doc__head">
        <h3 className="tb-doc__title">
          <BankText value={title} /> <span className="num tb-doc__no">№ {doc.number}</span>
        </h3>
        <StatusBadge status={doc.status} />
      </header>
      {doc.payee?.name ? (
        <p className="tb-doc__payee">
          <BankText value={doc.payee.name} />
        </p>
      ) : null}
      {detailRows(doc).map(([label, value]) => (
        <p key={label} className="num">
          <span className="tb-doc__label">{label}: </span>
          <BankText value={value} />
        </p>
      ))}
      <div className="tb-doc__line">
        {doc.amount ? <p className="num">{sumLine(doc)}</p> : null}
        {code ? (
          <p className="tb-doc__code num">
            <BankText value={t("twobanks.doc.code", { code, title: String(doc.details?.purpose_code_title ?? "") }).trim()} />
          </p>
        ) : null}
      </div>
    </article>
  );
}

/** «800,00 + комиссия 0,30 = 800,30 BYN»: все три числа — из документа банка. */
function sumLine(doc: Document): string {
  const total = formatMoney(doc.total_debit ?? doc.amount ?? "0.00", doc.currency ?? "BYN");
  if (isZero(doc.fee)) return t("twobanks.doc.free", { total });
  return t("twobanks.doc.sum", { amount: formatMoney(doc.amount ?? "0.00"), fee: formatMoney(doc.fee ?? "0.00"), total });
}
