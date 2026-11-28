/**
 * "BY97XUCB30130000000100010001" → "BY97 XUCB 3013 0000 0001 0001 0001": группы по четыре знака через
 * обычный пробел (так номер копируется как есть), перенос внутри номера запрещает класс .iban.
 */
export function formatIban(iban: string): string {
  const compact = iban.replace(/\s+/g, "").toUpperCase();
  return compact.replace(/(.{4})(?=.)/g, "$1 ");
}

/** Короткая форма для списков: «•• 0001». */
export function shortIban(iban: string): string {
  const compact = iban.replace(/\s+/g, "").toUpperCase();
  return `•• ${compact.slice(-4)}`;
}
