import { currentBank, type BankId } from "../bankChoice";

/** Банк на корне документа: чернила и тон стола выбирает tokens.css по data-bank. На вход в банк не влияет. */
export function applyBankLook(id: BankId = currentBank(), root: HTMLElement = document.documentElement): void {
  root.dataset.bank = id;
}
