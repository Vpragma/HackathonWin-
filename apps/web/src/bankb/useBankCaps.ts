import { useEffect, useState } from "react";
import type { Api } from "../api";
import type { BankCapabilities } from "../bankCaps";
import { useSession } from "../session/SessionProvider";
import { rememberDocumentNames } from "./orderTitle";

/** Банк не ответил — раздел меню не должен пропасть до перезагрузки страницы: спросим ещё, всё реже. */
export const PAUSES_MS = [2_000, 5_000, 15_000];

/** Список возможностей не меняется, пока человек в банке: спрашиваем один раз на вход. */
const cache = new WeakMap<Api, { token: string; caps: Promise<BankCapabilities | null> }>();

function load(api: Api, token: string): Promise<BankCapabilities | null> {
  const known = cache.get(api);
  if (known?.token === token) return known.caps;
  const caps = api.bank
    .capabilities(token)
    .then((value) => {
      rememberDocumentNames(value?.documents);
      return value;
    })
    .catch(() => {
      cache.delete(api); // банк не ответил — в следующий раз спросим снова
      return null;
    });
  cache.set(api, { token, caps });
  return caps;
}

/** Возможности банка, в который вошёл человек; ещё не пришли или банк их не отдаёт — null. */
export function useBankCaps(): BankCapabilities | null {
  const { api, session } = useSession();
  const token = session?.access_token ?? "";
  const [caps, setCaps] = useState<BankCapabilities | null>(null);
  useEffect(() => {
    let alive = true;
    let timer = 0;
    const ask = (tries: number) =>
      void load(api, token).then((value) => {
        if (!alive) return;
        setCaps(value);
        const pause = PAUSES_MS[tries];
        if (!cache.has(api) && pause) timer = window.setTimeout(() => ask(tries + 1), pause);
      });
    setCaps(null);
    if (token) ask(0);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [api, token]);
  return caps;
}
