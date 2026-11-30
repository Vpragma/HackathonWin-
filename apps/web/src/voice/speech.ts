/**
 * Речь распознаёт браузер (Web Speech API): здесь — только то, что нам от него нужно, и разбор его ответов.
 * Своего сервиса и ключей нет; звук на сервер помощника и в модель не уходит — страница получает от браузера готовый текст.
 */

/** Язык речи — русский, как у продукта. */
export const VOICE_LANG = "ru-RU";

interface Alternative {
  transcript: string;
  confidence: number;
}

interface Result {
  isFinal: boolean;
  [index: number]: Alternative;
}

export interface Results {
  length: number;
  [index: number]: Result;
}

/** Распознаватель браузера: `SpeechRecognition` или, в Chrome, Edge и Safari, `webkitSpeechRecognition`. */
export interface Recognizer {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onstart: (() => void) | null;
  onresult: ((event: { results: Results }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

type RecognizerClass = new () => Recognizer;

/** Распознаватель этого браузера. Нет его или страница открыта без https (микрофон не дадут) — null: кнопки нет. */
export function recognizer(): RecognizerClass | null {
  if (typeof window === "undefined" || window.isSecureContext === false) return null;
  const w = window as unknown as { SpeechRecognition?: RecognizerClass; webkitSpeechRecognition?: RecognizerClass };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

/** Почему голосового ввода нет: у каждой причины своя честная строка (texts/ui.ru.json, раздел voice). */
export type VoiceProblem = "unsupported" | "no_permission" | "no_microphone" | "no_network" | "not_recognized";

/** Ошибка браузера → причина словами. `aborted` — запись прервана (нами или другой вкладкой): сказать нечего. */
export function problemOf(error: string): VoiceProblem | null {
  switch (error) {
    case "aborted":
      return null;
    case "not-allowed":
      return "no_permission";
    case "audio-capture":
      return "no_microphone";
    case "network":
      return "no_network";
    case "no-speech":
      return "not_recognized";
    default:
      // service-not-allowed, language-not-supported и всё незнакомое: объект в браузере есть, а распознавать он не умеет
      return "unsupported";
  }
}

/**
 * Всё сказанное за эту запись одной строкой: готовые куски и тот, что браузер ещё уточняет. Собирается заново из полного
 * списка, поэтому повтор одного и того же события ничего не удваивает. Chrome на Android присылает ту же фразу снова и
 * длиннее («заплати», «заплати ковалёву»), каждую — готовой и с нулевой уверенностью: длинная заменяет короткую.
 */
export function spoken(results: Results): string {
  const parts: { text: string; sure: boolean }[] = [];
  for (let i = 0; i < results.length; i++) {
    const best = results[i]?.[0];
    const text = (best?.transcript ?? "").replace(/\s+/g, " ").trim();
    if (!text) continue;
    const prev = parts.at(-1);
    const part = { text, sure: results[i].isFinal && best.confidence > 0 };
    if (prev && !prev.sure && text.toLowerCase().startsWith(prev.text.toLowerCase())) parts[parts.length - 1] = part;
    else parts.push(part);
  }
  return parts.map((p) => p.text).join(" ");
}

/** Сказанное дописывается к тому, что уже набрано. */
export function append(typed: string, said: string): string {
  if (!said) return typed;
  return typed && !/\s$/.test(typed) ? `${typed} ${said}` : typed + said;
}
