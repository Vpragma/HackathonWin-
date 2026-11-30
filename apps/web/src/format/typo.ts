/**
 * Типографика русского текста на экране (круг 6 проверки вида: «висячие предлоги „Счёт по / фото“, „позвоните в /
 * банк“, разрывы „66,2 / %“, „ноябрь / 2026“, „Ольга / Николаевна“» — признак набора без ручной работы).
 *
 * Неразрывный пробел ставится: после слов в одну-две буквы и «№»; перед «%»; между месяцем и годом; перед
 * инициалами и между ними; перед тире. Только для показа: в сообщения помощнику текст уходит с обычными пробелами
 * (chat/useChat.ts).
 */
const NBSP = " ";
const SHORT = /(^|[\s(«„"“])([А-ЯЁа-яёA-Za-z]{1,2}|№|без|для|над|под|при|про|или|что|как) (?=\S)/gu;
const BEFORE_PERCENT = / (%|‰)/g;
const MONTH_YEAR =
  /(январ[ья]|феврал[ья]|марта?|апрел[ья]|ма[йя]|июн[ья]|июл[ья]|августа?|сентябр[ья]|октябр[ья]|ноябр[ья]|декабр[ья]) (\d{4})/giu;
const INITIALS = /([А-ЯЁа-яё]) ([А-ЯЁ]\.)/gu;
const DASH = / (—|–) /g;

export function typo(text: string): string {
  if (!text) return text;
  let out = text;
  // дважды: «и в банк» — после первой замены следующее короткое слово тоже находит пробел
  out = out.replace(SHORT, `$1$2${NBSP}`).replace(SHORT, `$1$2${NBSP}`);
  out = out.replace(BEFORE_PERCENT, `${NBSP}$1`);
  out = out.replace(MONTH_YEAR, `$1${NBSP}$2`);
  out = out.replace(INITIALS, `$1${NBSP}$2`).replace(INITIALS, `$1${NBSP}$2`);
  out = out.replace(DASH, `${NBSP}$1 `);
  return out;
}

/** Обратно к обычным пробелам — для текста, который уходит помощнику как реплика человека. */
export function plainSpaces(text: string): string {
  return text.replace(/ /g, " ");
}

const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "INPUT", "CODE", "PRE"]);

/** Узкие подписи (плитки, кнопки в ряд): склеенное «По реквизитам» не помещается и рвётся посреди слова. */
const OFF = '[data-typo="off"]';

/**
 * Типограф показа: обрабатывает узлы текста под `root` сейчас и при каждом изменении (React меняет текст — узел
 * обрабатывается снова). Атрибуты, поля ввода и код не трогает. Возвращает «выключить».
 */
export function startTypography(root: Node): () => void {
  const fix = (node: Node): void => {
    if (node.nodeType === Node.TEXT_NODE) {
      const parent = node.parentElement;
      if (!parent || SKIP.has(parent.tagName) || parent.isContentEditable || parent.closest(OFF)) return;
      const value = node.nodeValue ?? "";
      if (!value.includes(" ")) return;
      const next = typo(value);
      if (next !== value) node.nodeValue = next;
      return;
    }
    if (node.nodeType === Node.ELEMENT_NODE && SKIP.has((node as Element).tagName)) return;
    node.childNodes.forEach(fix);
  };
  fix(root);
  const observer = new MutationObserver((records) => {
    for (const r of records) {
      if (r.type === "characterData") fix(r.target);
      else r.addedNodes.forEach(fix);
    }
  });
  observer.observe(root, { subtree: true, childList: true, characterData: true });
  return () => observer.disconnect();
}
