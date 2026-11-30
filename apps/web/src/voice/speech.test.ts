/// <reference types="node" />
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { installFakeSpeech } from "./fakeSpeech";
import { append, problemOf, recognizer, spoken, type Results } from "./speech";

/** Ответ распознавателя: слова, готовы ли они и насколько браузер уверен. */
const heard = (...list: [text: string, final?: boolean, confidence?: number][]): Results =>
  list.map(([transcript, isFinal = false, confidence = 0.9]) => ({ isFinal, length: 1, 0: { transcript, confidence } }));

describe("слова из ответа браузера", () => {
  it("готовые куски и тот, что ещё уточняется, — одной строкой через пробел", () => {
    expect(spoken(heard(["заплати ковалёву", true], [" восемьсот рублей", true], [" за аренду"]))).toBe("заплати ковалёву восемьсот рублей за аренду");
    // Edge отдаёт куски с точкой и без пробела впереди
    expect(spoken(heard(["Заплати Ковалёву.", true], ["800 рублей.", true]))).toBe("Заплати Ковалёву. 800 рублей.");
  });

  it("пустые куски, переводы строк и лишние пробелы в поле не попадают", () => {
    expect(spoken(heard(["  заплати \n ковалёву ", true], ["", true], ["   "]))).toBe("заплати ковалёву");
    expect(spoken(heard())).toBe("");
  });

  it("Chrome на Android повторяет фразу длиннее — слова не удваиваются", () => {
    const growing = heard(["заплати", true, 0], ["Заплати ковалёву", true, 0], ["заплати ковалёву восемьсот", true, 0.92]);
    expect(spoken(growing)).toBe("заплати ковалёву восемьсот");
    expect(spoken(heard(["заплати", true, 0], ["заплати ковалёву", false, 0]))).toBe("заплати ковалёву");
  });

  it("сказанное дважды на самом деле — остаётся дважды: готовый кусок не съедается", () => {
    expect(spoken(heard(["да", true], ["да заплати", true]))).toBe("да да заплати");
    expect(spoken(heard(["сто", true], ["сто двадцать", true]))).toBe("сто сто двадцать");
  });

  it("дописывается к набранному: пробел ставится, только если его нет", () => {
    expect(append("", "заплати ковалёву")).toBe("заплати ковалёву");
    expect(append("Заплати", "ковалёву восемьсот")).toBe("Заплати ковалёву восемьсот");
    expect(append("Повтори прошлый платёж: ", "ковалёву")).toBe("Повтори прошлый платёж: ковалёву");
    expect(append("Заплати", "")).toBe("Заплати");
  });
});

describe("почему голоса нет", () => {
  it("у каждой ошибки браузера своя причина, незнакомая — «браузер не умеет», прерванная запись — не ошибка", () => {
    expect(problemOf("not-allowed")).toBe("no_permission");
    expect(problemOf("audio-capture")).toBe("no_microphone");
    expect(problemOf("network")).toBe("no_network");
    expect(problemOf("no-speech")).toBe("not_recognized");
    expect(problemOf("service-not-allowed")).toBe("unsupported");
    expect(problemOf("language-not-supported")).toBe("unsupported");
    expect(problemOf("что-то новое")).toBe("unsupported");
    expect(problemOf("aborted")).toBeNull();
  });
});

describe("распознаватель браузера", () => {
  const secure = Object.getOwnPropertyDescriptor(window, "isSecureContext");
  const setSecure = (value: boolean) => Object.defineProperty(window, "isSecureContext", { value, configurable: true });

  afterEach(() => {
    installFakeSpeech({ none: true });
    if (secure) Object.defineProperty(window, "isSecureContext", secure);
    else delete (window as { isSecureContext?: boolean }).isSecureContext;
  });

  it("берётся без приставки или с webkit; нет ни того ни другого — браузер не умеет", () => {
    installFakeSpeech({ none: true });
    expect(recognizer()).toBeNull();
    installFakeSpeech({ name: "SpeechRecognition" });
    expect(recognizer()).not.toBeNull();
    installFakeSpeech({ name: "webkitSpeechRecognition" });
    expect(recognizer()).not.toBeNull();
  });

  it("страница открыта без https — микрофон не дадут, кнопки нет", () => {
    installFakeSpeech();
    setSecure(false);
    expect(recognizer()).toBeNull();
    setSecure(true);
    expect(recognizer()).not.toBeNull();
  });
});

describe("код голоса (src/voice)", () => {
  // всё, что попадает в приложение: тесты и подмена распознавания в сборку не входят
  const dir = join(process.cwd(), "src", "voice");
  const files = readdirSync(dir).filter((name) => /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) && name !== "fakeSpeech.ts");
  const code = files.map((name) => readFileSync(join(dir, name), "utf-8").replace(/\/\*[\s\S]*?\*\//g, " ").replace(/(^|[^:])\/\/.*$/gm, "$1")).join(" ");

  it("не записывает звук и не ходит в сеть: слова даёт браузер", () => {
    expect(files.sort()).toEqual(["Voice.tsx", "speech.ts", "useVoice.ts"]);
    for (const word of ["getUserMedia", "mediaDevices", "MediaRecorder", "AudioContext", "fetch(", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "RTCPeerConnection", "../api"]) {
      expect(code, word).not.toContain(word);
    }
  });

  it("не умеет отправлять: ни формы, ни чата, ни нажатия за человека", () => {
    for (const word of ["requestSubmit", ".submit(", "send(", "ask(", "useShell", "useChat", ".click(", "dispatchEvent", "type=\"submit\""]) {
      expect(code, word).not.toContain(word);
    }
  });

  it("подмена распознавания в приложение не подключается", () => {
    const main = readdirSync(join(process.cwd(), "src"), { recursive: true, encoding: "utf-8" }).filter((name) => /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name));
    const users = main.filter((name) => readFileSync(join(process.cwd(), "src", name), "utf-8").includes("fakeSpeech\""));
    expect(users).toEqual([]);
  });
});
