/**
 * Распознавание речи для тестов — вместо браузера. Приложение этот файл не подключает: он нужен vitest и Playwright
 * (`page.addInitScript(installFakeSpeech, …)`), поэтому функция самодостаточная: в страницу она уходит текстом.
 * Управляет подменой тест: `window.__speech`.
 */
export interface FakeSpeech {
  /** Что страница просила у распознавателя, по порядку: start, stop, abort. */
  calls: string[];
  /** С какими настройками начата последняя запись. */
  asked: { lang: string; continuous: boolean; interimResults: boolean } | null;
  /** Микрофон открыт. */
  live: boolean;
  /** Браузер услышал слова: пока кусок не готов, он уточняется; готов — следующие слова станут новым куском. */
  hear(text: string, final?: boolean, confidence?: number): void;
  /** Ошибка браузера: not-allowed, audio-capture, network, no-speech, service-not-allowed… */
  fail(error: string): void;
  /** Браузер закончил запись сам: человек замолчал. */
  end(): void;
  /** Человек разрешил микрофон (если браузер спрашивал: ask). */
  allow(): void;
}

export interface FakeSpeechOptions {
  /** Браузер не умеет: объекта нет вовсе. */
  none?: boolean;
  /** Ошибка сразу после начала: человек не дал микрофон, микрофона нет… */
  deny?: string;
  /** Браузер спрашивает разрешение и ждёт ответа. */
  ask?: boolean;
  /** Под каким именем объект: без приставки или webkit, как в Chrome, Edge и Safari. */
  name?: "SpeechRecognition" | "webkitSpeechRecognition";
  /** Через сколько миллисекунд после «стоп» приходят последние слова. */
  tail?: number;
}

type Result = { 0: { transcript: string; confidence: number }; length: number; isFinal: boolean };

export function installFakeSpeech(options: FakeSpeechOptions = {}): void {
  let current: Fake | null = null;

  class Fake {
    lang = "";
    continuous = false;
    interimResults = false;
    maxAlternatives = 1;
    onstart: (() => void) | null = null;
    onresult: ((event: { results: Result[] }) => void) | null = null;
    onerror: ((event: { error: string }) => void) | null = null;
    onend: (() => void) | null = null;
    results: Result[] = [];

    start() {
      control.calls.push("start");
      if (current === this) throw new Error("InvalidStateError");
      control.asked = { lang: this.lang, continuous: this.continuous, interimResults: this.interimResults };
      current = this;
      setTimeout(() => {
        if (current !== this) return;
        if (options.deny) this.close(options.deny);
        else if (!options.ask) this.open();
      }, 0);
    }

    stop() {
      control.calls.push("stop");
      setTimeout(() => {
        if (current !== this) return;
        const last = this.results.at(-1);
        if (last && !last.isFinal) {
          last.isFinal = true;
          this.onresult?.({ results: this.results });
        }
        this.close();
      }, options.tail ?? 0);
    }

    abort() {
      control.calls.push("abort");
      if (current !== this) return;
      current = null;
      control.live = false;
      setTimeout(() => {
        this.onerror?.({ error: "aborted" });
        this.onend?.();
      }, 0);
    }

    open() {
      control.live = true;
      this.onstart?.();
    }

    close(error?: string) {
      current = null;
      control.live = false;
      if (error) this.onerror?.({ error });
      this.onend?.();
    }
  }

  const control: FakeSpeech = {
    calls: [],
    asked: null,
    live: false,
    hear(text, final = false, confidence = 0.9) {
      const rec = current;
      if (!rec) return;
      const result: Result = { 0: { transcript: text, confidence }, length: 1, isFinal: final };
      const last = rec.results.at(-1);
      if (last && !last.isFinal) rec.results[rec.results.length - 1] = result;
      else rec.results.push(result);
      rec.onresult?.({ results: rec.results });
    },
    fail(error) {
      current?.close(error);
    },
    end() {
      const last = current?.results.at(-1);
      if (last) last.isFinal = true;
      current?.close();
    },
    allow() {
      current?.open();
    },
  };

  const own = options.name ?? "webkitSpeechRecognition";
  for (const name of ["SpeechRecognition", "webkitSpeechRecognition"]) {
    // и настоящее распознавание браузера закрыто: тест никогда не включает микрофон и не ходит в сеть
    Object.defineProperty(window, name, { value: !options.none && name === own ? Fake : undefined, configurable: true, writable: true });
  }
  (window as unknown as { __speech: FakeSpeech }).__speech = control;
}
