import { hasText, t } from "../texts";

// Метки («[СЧЁТ_7]») — для модели и журнала, а не для человека (круг 2 проверяющих, А-53 и Б-17). На экране клиента — настоящее
// имя, если экран его знает, иначе — обычное слово. Экран «Что видела модель» показывает метки нарочно: он о том и есть.

const LABEL = /\[([А-ЯЁ]+)_(\d+)\]/g;
const WITH_WORD = /(?:([А-ЯЁа-яё]+) )?\[([А-ЯЁ]+)_(\d+)\]/g;

/** Есть ли в тексте метка. */
export function hasLabel(text: string | null | undefined): boolean {
  return /\[[А-ЯЁ]+_\d+\]/.test(text ?? "");
}

/** В тексте одна только метка: показывать в такой строке нечего. */
export function onlyLabel(text: string | null | undefined): boolean {
  return /^\s*\[[А-ЯЁ]+_\d+\]\s*$/.test(text ?? "");
}

/** Перед меткой уже стоит это же слово, в любом падеже: «счёт [СЧЁТ_7]», «получателя [КОНТРАГЕНТ_1]». */
function same(before: string, word: string): boolean {
  const stem = word.length > 3 ? word.slice(0, -1) : word;
  return before.toLowerCase().startsWith(stem.toLowerCase()) && before.length <= word.length + 2;
}

/**
 * «Нашёл контрагента: [КОНТРАГЕНТ_1]» → «Нашёл контрагента: получатель»; двое в одной строке — «получатель 1», «получатель 2».
 * Слово, которое и так стоит перед меткой, второй раз не пишется: «счёт [СЧЁТ_7]» → «счёт», а не «счёт счёт» (пробное жюри 01.12).
 */
export function plainLabels(text: string | null | undefined): string {
  const source = text ?? "";
  const kinds = new Map<string, Set<string>>();
  for (const [, kind, n] of source.matchAll(LABEL)) kinds.set(kind, (kinds.get(kind) ?? new Set()).add(n));
  return source.replace(WITH_WORD, (_all, before: string | undefined, kind: string, n: string) => {
    const key = `labels.${kind}`;
    const word = hasText(key) ? t(key) : t("labels.other");
    const several = kinds.get(kind)!;
    const number = several.size > 1 ? ` ${[...several].indexOf(n) + 1}` : "";
    if (before && same(before, word)) return before + number;
    return `${before ? `${before} ` : ""}${word}${number}`;
  });
}
