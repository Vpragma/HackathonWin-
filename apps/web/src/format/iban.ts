import { NBSP } from "./money";

/** "BY13NBRB3600900000002Z00AB00" → "BY13 NBRB 3600 9000 0000 2Z00 AB00" (группы по четыре знака). */
export function formatIban(iban: string): string {
  const compact = iban.replace(/\s+/g, "").toUpperCase();
  return compact.replace(/(.{4})(?=.)/g, `$1${NBSP}`);
}

/** Короткая форма для списков: «BY13 … AB00». */
export function shortIban(iban: string): string {
  const compact = iban.replace(/\s+/g, "").toUpperCase();
  if (compact.length <= 8) return compact;
  return `${compact.slice(0, 4)}${NBSP}…${NBSP}${compact.slice(-4)}`;
}
