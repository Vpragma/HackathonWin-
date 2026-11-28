import type { Document } from "../contracts/bank";
import { hasText, t } from "../texts";

/**
 * «Платёжное поручение № 57»: вид документа из texts/, номер — из банка. Вид, для которого в texts/ ещё
 * нет названия, показывается как «Документ», а не ломает экран.
 */
export function docTitle(doc: Pick<Document, "type" | "number"> & { details?: Document["details"] }): string {
  const key = `sign.doc_types.${doc.type ?? "other"}`;
  const kind = doc.type === "request" ? String((doc.details as Record<string, unknown> | null | undefined)?.kind ?? "") : "";
  const kindKey = `sign.request_titles.${kind}`;
  const docType = kind && hasText(kindKey) ? t(kindKey) : hasText(key) ? t(key) : t("sign.doc_types.other");
  return t("sign.title", { doc_type: docType, doc_number: doc.number });
}
