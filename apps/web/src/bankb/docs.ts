import { docTitle } from "../components/docTitle";
import type { Document } from "../contracts/bank";
import { detailRows, OWN_MOVES } from "../sign/DocDetails";

/**
 * О чём документ — первой строкой списка: получатель; у заявки без получателя — главное из неё («Новый лимит овердрафта:
 * 5 000,00 BYN вместо 3 000,00 BYN»); иначе — её название.
 */
export function orderName(doc: Document): string {
  if (doc.payee?.name && !OWN_MOVES.has(doc.type ?? "")) return doc.payee.name;
  const main = detailRows(doc).find(([, , kind]) => kind === "main");
  if (!main) return doc.title || docTitle(doc);
  const [label, value] = main;
  return value.startsWith(label) ? value : `${label}: ${value}`; // «Карта «Тропинка»», а не «Карта: Карта «Тропинка»»
}
