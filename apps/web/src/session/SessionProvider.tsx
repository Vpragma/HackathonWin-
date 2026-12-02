import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import type { Api, DemoProfile } from "../api";
import { ApiError } from "../api/errors";
import type { LoginResult } from "../contracts/bank";
import { chatSession, clearChatSession, rememberChatSession } from "../chat/useChat";
import { chooseBank, currentBank, type BankId } from "../bankChoice";
import { isGuest, keepTalk, keptTalk, savedGuest, saveGuest } from "./guest";

// Кто спрашивает, определяет вход в банк (пропуск сессии), а не текст сообщения.
// Пропуски живут только в этой вкладке (sessionStorage) и уходят в заголовке Authorization.

const STORAGE_KEY = "hw.session.v1";

export type SessionEndReason = "logout" | "expired";

interface SessionContextValue {
  api: Api;
  session: LoginResult | null;
  endReason: SessionEndReason | null;
  loginDemo(profile: DemoProfile): Promise<void>;
  /** Сайт по ссылке: новый гость без пароля, возвращение того же гостя, готовый клиент по паролю. */
  loginGuest(profile?: string): Promise<void>;
  resumeGuest(bank: BankId): Promise<void>;
  loginPassword(login: string, password: string): Promise<void>;
  logout(): Promise<void>;
  /**
   * Смена банка: куда перейти. Гость прежнего банка остаётся — его пропуск, черновики и разговор ждут до «Выйти»; если в
   * другом банке гость уже был, человек возвращается в него же. Готовый клиент выходит: его пропуск в браузере не хранится.
   */
  switchBank(bank: BankId): Promise<string>;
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

const BANKS: BankId[] = ["a", "b"];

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

  const loginGuest = useCallback(async (profile?: string) => {
    const result = await api.bank.guestLogin(profile);
    saveGuest(currentBank(), result);
    setEndReason(null);
    store(result);
  }, [api, store]);

  const resumeGuest = useCallback(
    async (bank: BankId) => {
      const saved = savedGuest(bank);
      if (!saved) return;
      try {
        await api.bank.getClient(saved.access_token);
      } catch (err) {
        // сутки прошли или сервер обновлён: этого гостя больше нет. Нет связи или сбой — вход остаётся, можно повторить
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) saveGuest(bank, null);
        throw err;
      }
      setEndReason(null);
      const talk = keptTalk(bank, saved.client.id);
      if (talk) rememberChatSession(talk);
      store(saved);
    },
    [api, store],
  );

  const loginPassword = useCallback(
    async (login: string, password: string) => {
      const result = await api.bank.passwordLogin(login, password);
      setEndReason(null);
      store(result);
    },
    [api, store],
  );

  const signOut = useCallback(async () => {
    const token = session?.access_token;
    store(null);
    setEndReason("logout");
    if (token) {
      try {
        await Promise.all([api.bank.logout(token), forgetMe(token)]);
      } catch {
        // Пропуск уже снят на нашей стороне; ответ банка здесь ничего не меняет.
      }
    }
  }, [api, session, store]);

  // «Выйти» — значит выйти: гость другого банка в этом браузере тоже больше не ждёт
  const logout = useCallback(async () => {
    if (isGuest(session?.client.id)) for (const bank of BANKS) saveGuest(bank, null);
    await signOut();
  }, [session, signOut]);

  const switchBank = useCallback(
    async (bank: BankId) => {
      const guest = session && isGuest(session.client.id) ? session : null;
      if (guest) {
        const from = currentBank();
        saveGuest(from, guest);
        keepTalk(from, guest.client.id, chatSession());
        store(null);
      } else await signOut();
      chooseBank(bank);
      try {
        if (guest && savedGuest(bank)) {
          await resumeGuest(bank);
          return "/";
        }
      } catch {
        // того гостя больше нет — обычный вход
      }
      return `/login?bank=${bank}`;
    },
    [session, signOut, resumeGuest, store],
  );

  const expire = useCallback(() => {
    if (isGuest(session?.client.id)) saveGuest(currentBank(), null);
    store(null);
    setEndReason("expired");
  }, [session, store]);

  const value = useMemo(
    () => ({ api, session, endReason, loginDemo, loginGuest, resumeGuest, loginPassword, logout, switchBank, expire, phoneUntil, expectPhone }),
    [api, session, endReason, loginDemo, loginGuest, resumeGuest, loginPassword, logout, switchBank, expire, phoneUntil, expectPhone],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

/** Помощник забывает пропуск сразу: после выхода историю разговоров по нему не прочитать. */
async function forgetMe(token: string): Promise<void> {
  try {
    await fetch("/agent/api/v1/logout", { method: "POST", headers: { Authorization: `Bearer ${token}` }, credentials: "same-origin" });
  } catch {
    // помощник недоступен: пропуск уже отозван банком, историю по нему не отдадут
  }
}

export function useSession(): SessionContextValue {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession вне SessionProvider");
  return ctx;
}
