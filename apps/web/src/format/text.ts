// Данные банка (названия, назначения) — это данные, а не разметка и не команды. React выводит их текстом,
// а здесь мы ещё и делаем видимыми символы, которые прячут или переворачивают текст: управление направлением
// (U+202A–U+202E, U+2066–U+2069), нулевой ширины (U+200B–U+200F, U+2060–U+2064, U+FEFF).
// Так «ИП Ковалёв» с невидимой вставкой не выглядит как настоящий «ИП Ковалёв».

const HIDDEN = /[\u200B-\u200F\u202A-\u202E\u2060-\u2064\u2066-\u2069\uFEFF]/g;

/** Видимая замена скрытого символа. */
export const HIDDEN_MARK = "�";

export interface RevealedText {
  text: string;
  hidden: number;
}

export function revealHidden(value: string): RevealedText {
  let hidden = 0;
  const text = value.replace(HIDDEN, () => {
    hidden += 1;
    return HIDDEN_MARK;
  });
  return { text, hidden };
}

/** Строка из данных банка, готовая к показу. */
export function bankText(value: string | null | undefined): string {
  return value ? revealHidden(value).text : "";
}
