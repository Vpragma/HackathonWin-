import { useEffect, useState } from "react";
import type { Api } from "../api";
import type { BankCapabilities } from "../bankCaps";
import { useSession } from "../session/SessionProvider";

/** Список возможностей не меняется, пока человек в банке: спрашиваем один раз на вход. */
const cache = new WeakMap<Api, { token: string; caps: Promise<BankCapabilities | null> }>();

function load(api: Api, token: string): Promise<BankCapabilities | null> {
  const known = cache.get(api);
  if (known?.token === token) return known.caps;
  const caps = api.bank.capabilities(token).catch(() => {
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
    setCaps(null);
    if (token) void load(api, token).then((value) => alive && setCaps(value));
    return () => {
      alive = false;
    };
  }, [api, token]);
  return caps;
}
