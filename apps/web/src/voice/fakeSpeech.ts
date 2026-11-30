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
  /** Запоздалый ответ записи, которую страница уже прервала: слова, ошибка и конец. Страница его принимать не должна. */
  late(text: string): void;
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

interface Result {
  0: { transcript: string; confidence: number };
  length: number;
  isFinal: boolean;
}

interface Fake {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onstart: (() => void) | null;
  onresult: ((event: { results: Result[] }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

// Без классов: функция уходит в страницу текстом, вспомогательного кода сборки там нет.
export function installFakeSpeech(options: FakeSpeechOptions = {}): void {
  let current: Fake | null = null;
  let recent: Fake | null = null; // последняя начатая запись, даже если она уже прервана
  let results: Result[] = [];

  const open = (rec: Fake) => {
    control.live = true;
    rec.onstart?.();
  };
  const close = (rec: Fake, error?: string) => {
    current = null;
    control.live = false;
    if (error) rec.onerror?.({ error });
    rec.onend?.();
  };
  const last = () => results[results.length - 1];

  const create = (): Fake => {
    const rec: Fake = {
      lang: "",
      continuous: false,
      interimResults: false,
      maxAlternatives: 1,
      onstart: null,
      onresult: null,
      onerror: null,
      onend: null,
      start: () => {
        control.calls.push("start");
        if (current === rec) throw new Error("InvalidStateError");
        control.asked = { lang: rec.lang, continuous: rec.continuous, interimResults: rec.interimResults };
        current = rec;
        recent = rec;
        results = [];
        setTimeout(() => {
          if (current !== rec) return;
          if (options.deny) close(rec, options.deny);
          else if (!options.ask) open(rec);
        }, 0);
      },
      stop: () => {
        control.calls.push("stop");
        setTimeout(() => {
          if (current !== rec) return;
          if (last() && !last().isFinal) {
            last().isFinal = true;
            rec.onresult?.({ results });
          }
          close(rec);
        }, options.tail ?? 0);
      },
      abort: () => {
        control.calls.push("abort");
        if (current !== rec) return;
        current = null;
        control.live = false;
        setTimeout(() => {
          rec.onerror?.({ error: "aborted" });
          rec.onend?.();
        }, 0);
      },
    };
    return rec;
  };

  const control: FakeSpeech = {
    calls: [],
    asked: null,
    live: false,
    hear: (text, final = false, confidence = 0.9) => {
      if (!current) return;
      const result: Result = { 0: { transcript: text, confidence }, length: 1, isFinal: final };
      if (last() && !last().isFinal) results[results.length - 1] = result;
      else results.push(result);
      current.onresult?.({ results });
    },
    fail: (error) => {
      if (current) close(current, error);
    },
    end: () => {
      if (current) close(current);
    },
    allow: () => {
      if (current) open(current);
    },
    late: (text) => {
      recent?.onresult?.({ results: [{ 0: { transcript: text, confidence: 0.9 }, length: 1, isFinal: true }] });
      recent?.onerror?.({ error: "network" });
      recent?.onend?.();
      recent?.onstart?.();
    },
  };

  function FakeRecognition() {
    return create(); // new FakeRecognition() отдаёт то, что вернула функция
  }
  const own = options.name ?? "webkitSpeechRecognition";
  for (const name of ["SpeechRecognition", "webkitSpeechRecognition"]) {
    // и настоящее распознавание браузера закрыто: тест никогда не включает микрофон и не ходит в сеть
    Object.defineProperty(window, name, { value: !options.none && name === own ? FakeRecognition : undefined, configurable: true, writable: true });
  }
  (window as unknown as { __speech: FakeSpeech }).__speech = control;
}
