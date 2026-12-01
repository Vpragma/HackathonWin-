import { createContext, useContext } from "react";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import type { Option } from "../contracts/agent_response";
import { plainSpaces } from "../format/typo";
import { t } from "../texts";
import type { ChatTurn } from "./useChat";
import "./reply-to.css";

/** Чего ждёт поле ввода после кнопки, которая сама ничего не отправляет: набранное — ответ на тот же вопрос. */
export interface ReplyTo {
  question: string;
  /** Это вопрос помощника — «Жду ответ: …»; иначе сказано, что написать, — «Напишите: …» (круг 2, Б, мелкие). */
  asked?: boolean;
  /** Кнопка под ошибкой: набранное уходит с её номером. Вопрос помощника номера не требует — его помнит сервис. */
  optionId?: string;
}

const QUESTIONS = { rephrase: t("chat.reply.rephrase"), new_payment: t("chat.reply.new_payment"), edit_requisites: "" };
const underError = (id: string): id is keyof typeof QUESTIONS => id in QUESTIONS;
/** Здесь второе нажатие осмысленно: курсор в поле, свежий статус. */
const AGAIN = new Set([...Object.keys(QUESTIONS), "check_status"]);

/** «Напишу сам», «Другая сумма», «Начать заново», «Уточню запрос», «Исправить реквизиты», «Новый платёж» — или null. */
export function replyTo(o: Option, turns: ChatTurn[]): ReplyTo | null {
  const action = (o.payload as { action?: unknown } | undefined)?.action;
  const answer = [...turns].reverse().find((x) => x.answer?.options?.includes(o) || x.answer?.error?.next?.includes(o))?.answer;
  if (action === "restart") return { question: t("chat.reply.restart") };
  if (action === "write" || action === "other") {
    const question = answer?.summary.split("\n")[0];
    return question ? { question, asked: true } : { question: t("chat.reply.other") };
  }
  if (answer?.error?.next?.includes(o) && underError(o.id)) return { question: QUESTIONS[o.id] || answer.error.what, asked: !QUESTIONS[o.id], optionId: o.id };
  return null;
}

/** Какие кнопки под ошибкой этого хода уже нажаты: второй раз тот же вариант не отправляется. */
export function usedButtons(turns: ChatTurn[], at: number): ReadonlySet<string> {
  const used = new Set<string>();
  for (const o of turns[at].answer?.error?.next ?? []) {
    if (AGAIN.has(o.id)) continue;
    for (let i = at + 1; i < turns.length; i++) {
      if (turns[i].optionId === o.id && turns[i].phase !== "failed") used.add(o.id);
      if (turns[i].answer?.error?.next?.some((x) => x.id === o.id)) break; // дальше нажимают уже кнопку новой ошибки
    }
  }
  // совет в ответе (экономия, находки): его фраза уже ушла в разговор; остальные советы по-прежнему можно нажать
  for (const item of turns[at].answer?.view?.items ?? []) {
    const said = plainSpaces(item.action_text ?? "").trim();
    if (said && turns.slice(at + 1).some((x) => x.text === said && x.phase !== "failed")) used.add(said);
  }
  return used;
}

const Used = createContext<ReadonlySet<string>>(new Set());

/** Нажат ли уже совет этой реплики: советы не исключают друг друга, второй раз не уходит только нажатый. */
export function useSaid(): (text: string) => boolean {
  const used = useContext(Used);
  return (text) => used.has(plainSpaces(text).trim());
}

/** Кнопка шлёт фразу, а в ленте видна её надпись. Вне разговора надписи нет — уходит одна фраза. */
const Labelled = createContext<((text: string, label: string) => void) | null>(null);
export const SayLabelled = Labelled.Provider;
export const useSayLabelled = () => useContext(Labelled);

/** Уже нажатые кнопки под ошибкой этой реплики. */
export const UsedButtons = Used.Provider;

/** Кнопка «что можно сделать» под ошибкой. */
export function NextButton({ option, disabled, onChoose }: { option: Option; disabled: boolean; onChoose: (o: Option) => void }) {
  const used = useContext(Used).has(option.id);
  return (
    <button type="button" className="option-button" disabled={disabled || used} onClick={() => onChoose(option)}>
      <BankText className="option-button__label" value={option.label} />
    </button>
  );
}

export function ReplyHint({ reply, onClear }: { reply: ReplyTo; onClear: () => void }) {
  return (
    <div className="reply-to" role="status">
      <p className="reply-to__text">
        <span className="reply-to__label">{t(reply.asked ? "chat.reply.label" : "chat.reply.write")}</span> <BankText value={reply.question} />
      </p>
      <button type="button" className="reply-to__close" aria-label={t("chat.reply.clear")} title={t("chat.reply.clear")} onClick={onClear}>
        <Icon name="close" size={16} />
      </button>
    </div>
  );
}
