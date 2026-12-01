import { useSyncExternalStore } from "react";
import { currentBank, type BankId } from "../bankChoice";
import { t } from "../texts";
import { namesItself } from "./look";

// Бланк, которого в банке ещё нет, озаглавлен так же, как потом карточка: банк, который называет документы сам, говорит
// их названия в своих возможностях (GET /v1/capabilities, documents) — оттуда же, откуда их берёт раздел.
const known: Partial<Record<BankId, Record<string, string>>> = {};
const listeners = new Set<() => void>();

export function rememberDocumentNames(documents: Record<string, string> | undefined, bank: BankId = currentBank()): void {
  if (!documents || known[bank] === documents) return;
  known[bank] = documents;
  listeners.forEach((f) => f());
}

function subscribe(f: () => void): () => void {
  listeners.add(f);
  return () => {
    listeners.delete(f);
  };
}

/** «Платёжное поручение», «Платёжная инструкция» — по банку входа. Банк называет сам, а названий ещё не прислал — «Документ». */
export function orderTitle(bank: BankId = currentBank()): string {
  return namesItself(bank) ? known[bank]?.payment_order || t("sign.doc_types.other") : t("sign.doc_types.payment_order");
}

/** То же для экрана: названия пришли — заголовок меняется сам. */
export function useOrderTitle(): string {
  return useSyncExternalStore(subscribe, () => orderTitle());
}
