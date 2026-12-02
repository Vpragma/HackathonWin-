// Ответ-заголовок со строками в `view.more_text` («Самые крупные траты … — 3:»): общий чат показывает строки под
// заголовком, помощник банка из ТЗ рисует ответ сам и брал только `summary`. Заголовок без строк ничего не говорит
// (02.12 23:20: «покажи три самых крупных платежа» — одно двоеточие). Ответ, где строки уже в тексте, не трогаем.

export function withRest(head: string, rest: string[] | null | undefined): string {
  if (!rest?.length || head.includes("\n") || !head.trimEnd().endsWith(":")) return head;
  return [head, ...rest].join("\n");
}
