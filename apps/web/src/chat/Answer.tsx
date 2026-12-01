import { useOrderTitle } from "../bankb/orderTitle";
import { useState } from "react";
import type { AgentResponse, Check, Fact, Option, StepRecord } from "../contracts/agent_response";
import { nameAndUnp } from "./asked";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { humanFormula } from "../format/formula";
import { PaperHead, PaperPlace } from "../v7/Paper";
import { NextButton } from "./replyTo";
import { NBSP } from "../format/money";
import { useNarrow } from "../components/useNarrow";
import { t, tAgent } from "../texts";
import { Duo, type DuoName } from "../v4/Duo";
import { Sheet } from "../v4/Sheet";
import "./plain-error.css";

const withUnit = (fact: Fact) => `${fact.value}${fact.unit ? `${NBSP}${fact.unit}` : ""}`;

/** Откуда цифра: подпись факта, источник, шаг и формула для расчёта — словами, без служебных имён. */
export function FactSource({ fact, facts = [], steps, id }: { fact: Fact; facts?: Fact[]; steps: StepRecord[]; id: string }) {
  const step = steps.find((s) => s.id === fact.source_step_id);
  return (
    <div className="fact-source" id={id} data-source={fact.source ?? "bank"} role="note">
      <span className="fact-source__icon" aria-hidden="true">
        <Icon name="info" size={16} />
      </span>
      <div className="fact-source__body">
        <div className="fact-source__head">
          <BankText className="fact-source__label" value={fact.label} />
          <span className="fact-source__value amount">{withUnit(fact)}</span>
        </div>
        <div className="fact-source__from">
          {t("chat.fact_source", { source: t(`route.sources.${fact.source ?? "bank"}`) })}
          {step ? ` · ${t("route.fact_step", { step: step.title || step.operation })}` : ""}
        </div>
        {/* В формуле — подписи фактов, а не служебные имена «f9 − f8». */}
        {fact.formula ? <div className="fact-source__formula">{t("route.fact_formula", { formula: humanFormula(fact.formula, facts) })}</div> : null}
      </div>
    </div>
  );
}

/** bare — заголовок уже написан рядом (строка паспорта): второй раз не пишем. */
export function ChecksList({ checks, title = t("chat.sections.checks"), bare = false }: { checks: Check[]; title?: string; bare?: boolean }) {
  if (!checks.length) return null;
  return (
    <section className="checks" aria-label={title}>
      {bare ? null : <h4 className="answer__section-title">{title}</h4>}
      <ul className="checks__list">
        {checks.map((c) => (
          <li key={c.code} className="check" data-check={c.result}>
            <span className="check__mark" aria-hidden="true">
              <Icon name={c.result === "passed" ? "check" : c.result === "not_checked" ? "info" : "alert"} size={14} />
            </span>
            <span className="check__result visually-hidden">{t(`chat.check_result.${c.result === "not_checked" ? "unknown" : c.result}`)}: </span>
            <span className="check__text">
              <BankText value={c.text} />
              {c.note ? (
                <>
                  {" "}
                  <BankText className="check__note" value={c.note} />
                </>
              ) : null}
            </span>
            {c.registry ? (
              <span className="check__light" data-light={c.registry.level}>
                {t(`sign.recipient_check_levels.${c.registry.level}`)}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Что помощник предположил — одной строкой под ответом. */
export function Assumptions({ answer }: { answer: AgentResponse }) {
  const items = answer.assumptions ?? [];
  if (!items.length) return null;
  return (
    <section className="assumptions" aria-label={t("chat.sections.assumptions")}>
      <span className="assumptions__title">{t("route.assumed")}:</span>
      <ul className="assumptions__list">
        {items.map((a, i) => (
          <li key={i}>
            {/* между допущениями стоит «·»: точка перед ним — лишняя, у последнего она остаётся */}
            <BankText value={i < items.length - 1 ? a.text.replace(/\.\s*$/u, "") : a.text} />
          </li>
        ))}
      </ul>
    </section>
  );
}

/** «Напишу сам», «Другая сумма»: не вариант ответа, а приглашение ответить словами — тихой ссылкой под вариантами. */
const OWN_WORDS = new Set(["write", "other"]);

/** Какую графу документа заполняет ответ: видно по тому, что несёт вариант (номер получателя, сумма, счёт, документ). */
type Field = "payee" | "amount" | "account" | "document" | "product";
const FIELD: [string, Field][] = [
  ["counterparty_id", "payee"],
  ["amount", "amount"],
  ["from_account_id", "account"],
  ["document_id", "document"],
  ["product_id", "product"],
  ["plan_id", "product"],
];
function askedField(options: Option[]): Field | null {
  for (const o of options) {
    const keys = Object.keys((o.payload as Record<string, unknown> | undefined) ?? {});
    const hit = FIELD.find(([key]) => keys.includes(key));
    if (hit) return hit[1];
  }
  return null;
}

/** С какого числа вариантов над списком встаёт поиск. */
const SEARCH_FROM = 5;

/**
 * Вопрос с вариантами — графа бланка, которую заполняете вы: сверху то, что вы уже сказали, под рамкой с закладкой «Вы» —
 * варианты строками со стрелкой. Варианты строит код, человек выбирает кнопкой; «Напишу сам» — тихо, последней строкой.
 */
export function Clarification({ answer, disabled, onChoose }: { answer: AgentResponse; disabled: boolean; onChoose: (o: Option) => void }) {
  const [find, setFind] = useState("");
  const order = useOrderTitle();
  const options = answer.options ?? [];
  if (!options.length) return null;
  const isOwn = (o: Option) => OWN_WORDS.has(String((o.payload as { action?: unknown } | undefined)?.action ?? ""));
  const choices = options.filter((o) => !isOwn(o));
  const own = options.filter(isOwn);
  const field = askedField(choices);
  // что человек уже сказал сам — остальные графы бланка; числа — из фактов ответа
  const said = (answer.facts ?? []).filter((f) => f.source === "user").slice(0, 2);
  // платёж ещё не собран — бланк-черновик
  const blank = !disabled && (field === "payee" || field === "amount" || field === "account");
  // «Напишу сам» и есть пустая графа: нажатие ведёт в поле внизу, второго места ввода на бланке нет
  const inField = field && !disabled ? own[0] : undefined;
  const words = find.trim().toLowerCase();
  const shown = words ? choices.filter((o) => `${o.label} ${o.hint ?? ""}`.toLowerCase().includes(words)) : choices;
  // имя крупно, «УНП …» мелко под ним; читалка и сервер слышат вариант прежними словами
  const button = (o: Option, quiet: boolean) => {
    const face = nameAndUnp(o.label, o.hint);
    return (
    <li key={o.id}>
      <button
        type="button"
        className="option-button"
        data-own={quiet ? "true" : undefined}
        aria-label={face.name === o.label ? undefined : [o.label, o.hint].filter(Boolean).join(" ")}
        disabled={disabled}
        onClick={() => onChoose(o)}
      >
        <span className="option-button__text">
          <BankText className="option-button__label" value={face.name} />
          {face.hint ? <BankText className="option-button__hint" value={face.hint} /> : null}
        </span>
        <Icon name={quiet ? "pen" : "chevron-right"} size={20} className="option-button__go" />
      </button>
    </li>
    );
  };
  return (
    <section className="clarification p7" data-state={blank ? "draft" : "ready"} aria-label={t("chat.clarify_choose")}>
      {blank ? <PaperHead as="p" title={order} note={t("v7.feed.blank")} /> : null}
      {said.length && !disabled ? (
        <dl className="p7-cells clarification__said">
          {said.map((f) => (
            <div key={f.id} className="p7-cell" data-half={said.length > 1 ? "true" : undefined}>
              <dt className="p7-label">{f.label}</dt>
              <dd className="p7-cell__v">
                <BankText value={withUnit(f)} />
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
      {answer.clarification_reason ? <p className="clarification__reason">{answer.clarification_reason}</p> : null}
      <p className="visually-hidden">{t("chat.clarify_choose")}</p>
      {choices.length > SEARCH_FROM && !disabled ? (
        <label className="clarification__find">
          <Icon name="search" size={20} />
          <input type="search" value={find} placeholder={t("v7.feed.find")} aria-label={t("v7.feed.find")} onChange={(e) => setFind(e.target.value)} />
        </label>
      ) : null}
      <ul className="clarification__options" data-many={choices.length > SEARCH_FROM ? "true" : undefined}>
        {shown.map((o) => button(o, false))}
        {shown.length ? null : (
          <li className="clarification__none" role="status">
            {t("v7.feed.none")}
          </li>
        )}
        {own.filter((o) => o !== inField).map((o) => button(o, true))}
      </ul>
      {/* в разметке — после вариантов: первым с клавиатуры и вслух идёт выбор, а не «Напишу сам»; на листе графа стоит над ними (order) */}
      {field && !disabled ? (
        <div className="p7-cell clarification__ask" data-ask="true">
          <p className="p7-label">{t(`v7.feed.field.${field}`)}</p>
          {inField ? (
            <button type="button" className="option-button clarification__write" data-own="true" onClick={() => onChoose(inField)}>
              <Icon name="pen" size={20} className="option-button__go" />
              <BankText className="option-button__label" value={inField.label} />
            </button>
          ) : null}
          <span className="p7-flag" aria-hidden="true">
            {t("v7.feed.you")}
          </span>
        </div>
      ) : null}
      {blank ? (
        <div className="clarification__place" aria-hidden="true">
          <PaperPlace byLabel={t("v7.will_fill")} />
        </div>
      ) : null}
    </section>
  );
}

/** Знак к ошибке — о чём она: деньги, реквизиты, закрытый счёт, банк. */
const ERROR_DUO: Record<string, DuoName> = {
  INSUFFICIENT_FUNDS: "wallet",
  LIMIT_EXCEEDED: "wallet",
  INVALID_REQUISITES: "document",
  NOT_FOUND: "document",
  AMBIGUOUS: "document",
  DUPLICATE_SUSPECTED: "document",
  ALREADY_PROCESSED: "document",
  ACCOUNT_BLOCKED: "lock",
  ACCESS_DENIED: "lock",
  PAYEE_BLOCKED: "lock",
  BANK_LIMIT_OPERATION: "lock",
  BANK_LIMIT_DRAFT: "lock",
  BANK_LIMIT_DAY: "lock",
  BANK_LIMIT_COUNT: "lock",
  DRAFTS_STOPPED: "lock",
  OPERATION_DISABLED: "lock",
  ASSISTANT_DISABLED: "lock",
  BANK_UNAVAILABLE: "bank",
  STATUS_UNKNOWN: "bank",
  TIMEOUT: "bank",
};

/** Простые случаи: ничего не случилось и ничего не сделано — разбирать по пунктам нечего. */
export const PLAIN_ERRORS = new Set(["NOT_FOUND"]);

function PlainError({ error, disabled, onChoose }: { error: NonNullable<AgentResponse["error"]>; disabled: boolean; onChoose: (o: Option) => void }) {
  const hint = error.next_text || error.why;
  return (
    <section className="error-block error-block--plain" data-tone="quiet" aria-label={t("chat.sections.error")}>
      <p className="error-block__what">
        <BankText value={error.what} />
      </p>
      {hint ? (
        <p className="error-block__why">
          <BankText value={hint} />
        </p>
      ) : null}
      {error.next?.length ? (
        <ul className="clarification__options">
          {error.next.map((o) => (
            <li key={o.id}>
              <NextButton option={o} disabled={disabled} onChoose={onChoose} />
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

/** «Подготовить на весь остаток» — не то, о чём просил человек: предлагаем вторым. «Отменить» — последним, в строке ссылок. */
const NEXT_RANK: Record<string, number> = { reduce_amount: 1, cancel: 2 };
const rank = (o: Option) => NEXT_RANK[o.id] ?? 0;

/** Разбор ошибки по четырём пунктам: что, почему, что уже сделано, что можно сделать. Код человеку не показываем. */
export function ErrorBlock({ answer, disabled, onChoose }: { answer: AgentResponse; disabled: boolean; onChoose: (o: Option) => void }) {
  const narrow = useNarrow();
  const [more, setMore] = useState(false);
  const e = answer.error;
  if (!e) return null;
  // «не нашёл» — не авария: одна-две строки и кнопки, без «Что я уже сделал» (круг живых проверяющих, раздел В)
  if (PLAIN_ERRORS.has(e.code)) return <PlainError error={e} disabled={disabled} onChoose={onChoose} />;
  const warn = ["BANK_UNAVAILABLE", "STATUS_UNKNOWN", "LLM_UNAVAILABLE", "LLM_BUDGET_EXCEEDED", "STEP_LIMIT", "TIMEOUT"].includes(e.code);
  if (narrow) {
    // главное число экрана — сколько не хватает; числа — из фактов ответа, экран сам ничего не считает
    const named = (label: string) => answer.facts?.find((f) => f.kind === "money" && f.label === label);
    const lack = e.code === "INSUFFICIENT_FUNDS" ? named(tAgent("fact_labels.shortfall")) : undefined;
    const has = lack ? named(tAgent("fact_labels.available")) : undefined;
    const next = [...(e.next ?? [])].sort((a, b) => rank(a) - rank(b));
    const main = next.filter((o, i) => o.id !== "cancel" || i === 0);
    const cancel = next.find((o) => !main.includes(o));
    const details = Boolean(e.why || e.next_text);
    return (
      <section className="error-block p7-scope" data-tone={warn ? "warn" : "danger"} data-lack={lack ? "true" : undefined} aria-label={t("chat.sections.error")}>
        {lack ? (
          <div className="error-block__lack">
            <p className="visually-hidden">
              <BankText value={e.what} />
            </p>
            <p className="error-block__label">{lack.label}</p>
            <p className="error-block__sum">
              <span className="amount big-money">
                {lack.value}
                {lack.unit ? <span className="big-money__cur">{`${NBSP}${lack.unit}`}</span> : null}
              </span>
            </p>
            {has ? <p className="error-block__line">{t("v6.on_account", { amount: withUnit(has) })}</p> : null}
          </div>
        ) : (
          <div className="error-block__head">
            <Duo name={ERROR_DUO[e.code] ?? "alert"} size={28} className="error-block__art" />
            <p className="error-block__what">
              <BankText value={e.what} />
            </p>
          </div>
        )}
        {e.done?.length ? (
          <p className="error-block__line">
            <BankText value={e.done[0]} />
          </p>
        ) : null}
        {main.length ? (
          <ul className="clarification__options">
            {main.map((o) => (
              <li key={o.id}>
                <NextButton option={o} disabled={disabled} onChoose={onChoose} />
              </li>
            ))}
          </ul>
        ) : null}
        {cancel || details ? (
          <div className="error-block__row">
            {cancel ? <NextButton option={cancel} disabled={disabled} onChoose={onChoose} /> : null}
            {details ? (
              <button type="button" className="answer__more error-block__more" onClick={() => setMore(true)}>
                {t("v6.error_why")}
              </button>
            ) : null}
          </div>
        ) : null}
        {more ? (
          <Sheet title={t("v6.error_why")} onClose={() => setMore(false)}>
            {lack ? (
              <p className="sheet__text">
                <BankText value={e.what} />
              </p>
            ) : null}
            {e.why ? (
              <p className="sheet__text">
                <BankText value={e.why} />
              </p>
            ) : null}
            {e.next_text ? (
              <p className="sheet__text">
                <BankText value={e.next_text} />
              </p>
            ) : null}
          </Sheet>
        ) : null}
      </section>
    );
  }
  return (
    <section className="error-block p7-scope" data-tone={warn ? "warn" : "danger"} aria-label={t("chat.sections.error")}>
      <div className="error-block__head">
        <Duo name={ERROR_DUO[e.code] ?? "alert"} size={32} className="error-block__art" />
        <p className="error-block__what">
          <BankText value={e.what} />
        </p>
      </div>
      {e.why ? (
        <p className="error-block__why">
          <span className="visually-hidden">{tAgent("error_parts.why")}: </span>
          <BankText value={e.why} />
        </p>
      ) : null}
      {e.done?.length ? (
        <div className="error-block__done">
          <h4 className="answer__section-title">{tAgent("error_parts.done")}</h4>
          <ul>
            {e.done.map((d, i) => (
              <li key={i}>
                <BankText value={d} />
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {e.next?.length || e.next_text ? (
        <div className="error-block__next">
          <h4 className="answer__section-title">{tAgent("error_parts.next")}</h4>
          {e.next_text ? <BankText value={e.next_text} /> : null}
          {e.next?.length ? (
            <ul className="clarification__options">
              {[...e.next].sort((a, b) => rank(a) - rank(b)).map((o) => (
                <li key={o.id}>
                  <NextButton option={o} disabled={disabled} onChoose={onChoose} />
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

/** Отказ — не авария, а граница: спокойный текст и знак «замок» там, где подписывает только человек. */
/** Начало отказа, которое телефон показывает сразу: одна-две фразы, остальное — под «Подробнее». */
export function refusalLead(text: string): string {
  const phrases = text.match(/[^.!?]+[.!?]+(?=\s|$)|[^.!?]+$/gu) ?? [text];
  let short = "";
  for (const phrase of phrases) {
    if (short && (short + phrase).length > 120) break;
    short += phrase;
  }
  return short.trim();
}

export function RefusalBlock({ answer }: { answer: AgentResponse }) {
  const narrow = useNarrow();
  const [more, setMore] = useState(false);
  const r = answer.refusal;
  if (!r) return null;
  // на телефоне — суть одной-двумя фразами, остальное листом снизу
  const short = refusalLead(r.text);
  const cut = narrow && short.length < r.text.trim().length;
  return (
    <section className="refusal" data-refusal={r.code} data-tone={r.code === "injection_detected" ? "warn" : "neutral"}>
      <Duo name={r.code === "no_sign_without_human" ? "lock" : r.code === "injection_detected" ? "alert" : "shield"} size={32} className="refusal__art" />
      <div className="refusal__body">
        <p className="refusal__stop">{t("route.refused")}</p>
        <p className="refusal__text">
          <BankText value={cut ? short : r.text} />
        </p>
        {cut ? (
          <button type="button" className="answer__more refusal__more" onClick={() => setMore(true)}>
            {t("v4.more")}
          </button>
        ) : null}
        {more ? (
          <Sheet title={t("route.refused")} onClose={() => setMore(false)}>
            <p className="sheet__text">
              <BankText value={r.text} />
            </p>
          </Sheet>
        ) : null}
      </div>
    </section>
  );
}
