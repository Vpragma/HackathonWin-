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

export function saveGuest(bank: BankId, value: LoginResult | null): void {
  try {
    if (value) localStorage.setItem(`${KEY}.${bank}`, JSON.stringify(value));
    else localStorage.removeItem(`${KEY}.${bank}`);
  } catch {
    // хранилища нет — гость живёт до закрытия вкладки
  }
}
