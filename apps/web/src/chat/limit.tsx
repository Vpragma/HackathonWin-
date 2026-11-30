import { useEffect, useState } from "react";
import type { AgentApi } from "../api/agent";
import { ApiError } from "../api/errors";
import { t } from "../texts";
import { plural } from "../twobanks/differences";
import "./limit.css";

// Длина сообщения (круг 2 проверяющих, Б-22): предел — один и тот же на сервере и на экране, экран его спрашивает. Длиннее —
// правда словами, а не «проверьте соединение», и набранный текст не теряется.

/** Пока сервер не назвал предел: больше помощник не принимает ни от кого. */
export const DEFAULT_LIMIT = 4000;

/** С какой доли предела видно, сколько ещё можно написать. */
const NEAR = 0.8;

/** Знаков столько же, сколько насчитает сервер: смайлик — один знак, а не два. */
export function lengthOf(text: string): number {
  return [...text].length;
}

const grouped = (n: number) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");

/** «Слишком длинно: 1 923 знака, можно до 1 000. Сократите или разбейте на два сообщения.» */
export function tooLongText(text: string, limit: number): string {
  const n = lengthOf(text);
  return t("chat.errors.too_long", { count: grouped(n), chars: t(`chat.chars.${plural(n)}`), limit: grouped(limit) });
}

/** Отказ из-за длины: адрес сайта (413) или помощник (предел гостя). */
export function isTooLong(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 413 || err.code === "MESSAGE_TOO_LONG" || err.code === "GUEST_LENGTH");
}

/** Предел сообщения для этого входа — с сервера. Не ответил — общий предел помощника. */
export function useMessageLimit(agent: AgentApi, token: string): number {
  const [limit, setLimit] = useState(DEFAULT_LIMIT);
  useEffect(() => {
    if (!token) return undefined;
    let alive = true;
    agent.assistantMode(token).then(
      (m) => alive && m.max_message && setLimit(m.max_message),
      () => undefined,
    );
    return () => {
      alive = false;
    };
  }, [agent, token]);
  return limit;
}

/** У поля: заранее — сколько набрано из скольких, дальше предела — что не так и что сделать. */
export function LengthNote({ text, limit }: { text: string; limit: number }) {
  const n = lengthOf(text.trim());
  if (n > limit)
    return (
      <p className="length-note notice notice--warn" role="alert">
        {tooLongText(text.trim(), limit)}
      </p>
    );
  if (n <= limit * NEAR) return null;
  return <p className="length-note length-note--near num">{t("chat.chars.of", { count: grouped(n), limit: grouped(limit) })}</p>;
}
