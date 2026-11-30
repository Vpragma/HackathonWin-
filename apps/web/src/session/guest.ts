import type { BankId } from "../bankChoice";
import type { LoginResult } from "../contracts/bank";

// Гость сайта (docs/21, раздел 1.1): пароля у него нет, поэтому его пропуск живёт в этом браузере сутки от последнего
// действия — закрыл вкладку, вернулся и продолжил тем же гостем. Пропуск клиента и сотрудника так не хранится.

const KEY = "hw.guest.v1";
const GUEST_ID = /^cl_guest\d+$/;

export function isGuest(clientId: string | undefined | null): boolean {
  return GUEST_ID.test(clientId ?? "");
}

export function savedGuest(bank: BankId): LoginResult | null {
  try {
    const raw = localStorage.getItem(`${KEY}.${bank}`);
    if (!raw) return null;
    const value = JSON.parse(raw) as LoginResult;
    return isGuest(value.client?.id) ? value : null;
  } catch {
    return null;
  }
}

const TALK = "hw.guest.talk.v1";

/** Ушёл в другой банк — запомнить, на каком разговоре остановился: вернётся тем же гостем и увидит его. */
export function keepTalk(bank: BankId, clientId: string, talk: string | null): void {
  try {
    if (talk) sessionStorage.setItem(`${TALK}.${bank}`, JSON.stringify({ client: clientId, talk }));
    else sessionStorage.removeItem(`${TALK}.${bank}`);
  } catch {
    // хранилища нет — разговор найдётся в «Недавних»
  }
}

/** Разговор, на котором этот гость остановился в этом банке. */
export function keptTalk(bank: BankId, clientId: string): string | null {
  try {
    const value = JSON.parse(sessionStorage.getItem(`${TALK}.${bank}`) ?? "null") as { client?: string; talk?: string } | null;
    return value?.client === clientId ? (value.talk ?? null) : null;
  } catch {
    return null;
  }
}

export function saveGuest(bank: BankId, value: LoginResult | null): void {
  try {
    if (value) localStorage.setItem(`${KEY}.${bank}`, JSON.stringify(value));
    else localStorage.removeItem(`${KEY}.${bank}`);
  } catch {
    // хранилища нет — гость живёт до закрытия вкладки
  }
}
