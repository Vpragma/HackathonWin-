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
}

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
    () => ({ api, session, endReason, loginDemo, logout, expire }),
    [api, session, endReason, loginDemo, logout, expire],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession вне SessionProvider");
  return ctx;
}
