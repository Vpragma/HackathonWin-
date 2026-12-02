import type { BankId } from "../bankChoice";
import type { LoginResult } from "../contracts/bank";

// Гость сайта (docs/21, раздел 1.1): пароля у него нет. Его пропуск живёт только в этой вкладке (sessionStorage): закрыл
// вкладку — пропуск из браузера стёрт (запись 02.12 08:15, п. 3: пропуск — не в постоянном хранилище браузера).

const KEY = "hw.guest.v1";
const GUEST_ID = /^cl_guest\d+$/;

export function isGuest(clientId: string | undefined | null): boolean {
  return GUEST_ID.test(clientId ?? "");
}

export function savedGuest(bank: BankId): LoginResult | null {
  try {
    localStorage.removeItem(`${KEY}.${bank}`); // пропуск, сохранённый прежней сборкой, стирается
    const raw = sessionStorage.getItem(`${KEY}.${bank}`);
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
    if (value) sessionStorage.setItem(`${KEY}.${bank}`, JSON.stringify(value));
    else sessionStorage.removeItem(`${KEY}.${bank}`);
  } catch {
    // хранилища нет — гость живёт до закрытия вкладки
  }
}
