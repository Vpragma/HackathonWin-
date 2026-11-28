import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import type { Api, DemoProfile } from "../api";
import type { LoginResult } from "../contracts/bank";
import { clearChatSession } from "../chat/useChat";

// Кто спрашивает, определяет вход в банк (пропуск сессии), а не текст сообщения.
// Пропуски живут только в этой вкладке (sessionStorage) и уходят в заголовке Authorization.

const STORAGE_KEY = "hw.session.v1";

export type SessionEndReason = "logout" | "expired";

interface SessionContextValue {
  api: Api;
  session: LoginResult | null;
  endReason: SessionEndReason | null;
  loginDemo(profile: DemoProfile): Promise<void>;
  logout(): Promise<void>;
  /** Банк ответил 401: пропуск больше не действует. */
  expire(): void;
  /**
   * До какого момента окно «телефон» ждёт SMS (мс с 1970 года). Ставит его только нажатие человеком
   * «Подписать» (запрос кода): без этого действия страница не ходит за кодами вовсе (Р-27).
   */
  phoneUntil: number;
  expectPhone(ms?: number): void;
}

/** Код живёт 300 секунд (CONTRACTS.md, раздел 5) — столько «телефон» и слушает банк. */
const PHONE_WAIT_MS = 300_000;

const SessionContext = createContext<SessionContextValue | null>(null);

function readStored(): LoginResult | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as LoginResult) : null;
  } catch {
    return null;
  }
}

export function SessionProvider({ api, children }: { api: Api; children: ReactNode }) {
  const [session, setSession] = useState<LoginResult | null>(readStored);
  const [endReason, setEndReason] = useState<SessionEndReason | null>(null);
  const [phoneUntil, setPhoneUntil] = useState(0);
  const expectPhone = useCallback((ms: number = PHONE_WAIT_MS) => setPhoneUntil(Date.now() + ms), []);

  const store = useCallback((value: LoginResult | null) => {
    if (value) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(value));
    else {
      sessionStorage.removeItem(STORAGE_KEY);
      // Диалог принадлежит тому, кто вошёл: при выходе он не переходит к следующему входу.
      clearChatSession();
    }
    setSession(value);
  }, []);

  const loginDemo = useCallback(
    async (profile: DemoProfile) => {
      const result = await api.bank.demoLogin(profile);
      setEndReason(null);
      store(result);
    },
    [api, store],
  );

  const logout = useCallback(async () => {
    const token = session?.access_token;
    store(null);
    setEndReason("logout");
    if (token) {
      try {
        await api.bank.logout(token);
      } catch {
        // Пропуск уже снят на нашей стороне; ответ банка здесь ничего не меняет.
      }
    }
  }, [api, session, store]);

  const expire = useCallback(() => {
    store(null);
    setEndReason("expired");
  }, [store]);

  const value = useMemo(
    () => ({ api, session, endReason, loginDemo, logout, expire, phoneUntil, expectPhone }),
    [api, session, endReason, loginDemo, logout, expire, phoneUntil, expectPhone],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession вне SessionProvider");
  return ctx;
}
