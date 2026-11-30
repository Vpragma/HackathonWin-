import { hasText, t } from "../texts";

// Метки («[СЧЁТ_7]») — для модели и журнала, а не для человека (круг 2 проверяющих, А-53 и Б-17). На экране клиента — настоящее
// имя, если экран его знает, иначе — обычное слово. Экран «Что видела модель» показывает метки нарочно: он о том и есть.

const LABEL = /\[([А-ЯЁ]+)_(\d+)\]/g;

/** Есть ли в тексте метка. */
export function hasLabel(text: string | null | undefined): boolean {
  return /\[[А-ЯЁ]+_\d+\]/.test(text ?? "");
}

/** В тексте одна только метка: показывать в такой строке нечего. */
export function onlyLabel(text: string | null | undefined): boolean {
  return /^\s*\[[А-ЯЁ]+_\d+\]\s*$/.test(text ?? "");
}

/** «Нашёл контрагента: [КОНТРАГЕНТ_1]» → «Нашёл контрагента: получатель»; двое в одной строке — «получатель 1», «получатель 2». */
export function plainLabels(text: string | null | undefined): string {
  const source = text ?? "";
  const kinds = new Map<string, Set<string>>();
  for (const [, kind, n] of source.matchAll(LABEL)) kinds.set(kind, (kinds.get(kind) ?? new Set()).add(n));
  return source.replace(LABEL, (_all, kind: string, n: string) => {
    const key = `labels.${kind}`;
    const word = hasText(key) ? t(key) : t("labels.other");
    const several = kinds.get(kind)!;
    return several.size > 1 ? `${word} ${[...several].indexOf(n) + 1}` : word;
  });
}
