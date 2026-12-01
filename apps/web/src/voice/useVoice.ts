import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { useLocation } from "react-router";
import { append, problemOf, recognizer, spoken, VOICE_LANG, type Recognizer, type VoiceProblem } from "./speech";

/** Длина реплики — как у запроса чата (ChatRequest.message). */
const MAX_LEN = 4000;
/** Забытый микрофон сам не слушает: через две минуты запись останавливается, нажать можно снова. */
const MAX_MS = 120_000;
/** Столько ждём последних слов после остановки; браузер не закончил сам — прерываем: «остановлено» значит остановлено. */
const LAST_WORDS_MS = 4000;
/** Браузер так и не включил микрофон (служба речи молчит): говорим об этом, а не оставляем «Включаю микрофон…». */
const START_MS = 30_000;
/** Запись оборвалась, едва начавшись: так Chrome на Android отвечает на непрерывную запись. Пробуем один раз без неё. */
const BROKEN_MS = 700;

export type VoiceState =
  | "off" // записи нет, сказать нечего
  | "starting" // браузер включает микрофон или спрашивает разрешение
  | "listening" // слушаю
  | "stopped" // запись остановлена, слов не было
  | "recognized" // запись остановлена, слова в поле: проверить и отправить самому
  | VoiceProblem; // почему не вышло

export interface Voice {
  /** Браузер умеет распознавать речь. Не умеет — кнопки нет. */
  supported: boolean;
  state: VoiceState;
  /** Микрофон включён или включается. */
  on: boolean;
  /** Кнопка: начать или остановить. */
  toggle(): void;
  /** «Остановить» и Esc: то, что уже сказано, остаётся в поле. Ничего не отправляется. */
  stop(): void;
  /** Человек пишет сам: запись останавливается, в поле — ровно то, что он написал. */
  typed(value: string): void;
  /** Реплика уходит (или поле занимает подсказка): запись прервана. Ответ — диктовали ли эту реплику. */
  finish(): boolean;
}

interface VoiceField {
  /** Поле ввода: по ходу речи оно показывает последние слова. */
  field: RefObject<HTMLTextAreaElement | null>;
  text: string;
  setText: (value: string) => void;
  /** Помощник отвечает или отключён: записи в это время нет. */
  blocked: boolean;
}

/**
 * Голосовой ввод в поле помощника (15.6). Речь распознаёт браузер; сказанное встаёт в поле по ходу речи и дописывается к
 * набранному. Отправить отсюда нельзя: хук не знает, как отправляется реплика, — ни по паузе, ни по слову «отправь».
 * Запись кончается сама, когда реплика ушла, нажато что-то вне поля, открыт другой экран, вкладка свёрнута.
 */
export function useVoice({ field, text, setText, blocked }: VoiceField): Voice {
  const [supported] = useState(() => recognizer() !== null);
  const [state, setState] = useState<VoiceState>("off");
  const session = useRef<Recognizer | null>(null); // запись, чьи слова мы ещё принимаем
  const heard = useRef(false); // эта запись дала слова
  const byHand = useRef(false); // запись остановил человек
  const dictated = useRef(false); // в этой реплике была диктовка
  const now = useRef({ text, setText });
  now.current = { text, setText };
  const { pathname } = useLocation();
  const on = state === "starting" || state === "listening";

  /** Прервать запись: браузер больше ничего не пришлёт, а пришлёт — не примем. Поле остаётся как есть. */
  const drop = useCallback((next: VoiceState) => {
    const rec = session.current;
    session.current = null;
    if (rec) {
      try {
        rec.abort();
      } catch {
        // уже закончилась сама
      }
    }
    setState(next);
  }, []);

  /** Запись кончилась не по нашей воле: ушли с экрана, свернули вкладку. Слова в поле — их ещё предстоит проверить. */
  const interrupt = useCallback(() => {
    if (session.current) drop(heard.current ? "recognized" : "stopped");
  }, [drop]);

  const start = useCallback((continuous = true) => {
    const Browser = recognizer();
    if (!Browser) return;
    drop("starting");
    heard.current = false;
    byHand.current = false;
    const typed = now.current.text;
    let rec: Recognizer;
    try {
      rec = new Browser();
    } catch {
      drop("unsupported");
      return;
    }
    rec.lang = VOICE_LANG;
    rec.continuous = continuous; // пауза посреди фразы записи не обрывает (Chrome на Android этого не умеет — обрывает)
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    const mine = () => session.current === rec;
    let began = 0;
    const again = () => {
      // оборвалась сразу и молча — второй раз просим обычную запись, до первой паузы
      if (byHand.current || !continuous || heard.current || !began || performance.now() - began > BROKEN_MS) return false;
      session.current = null;
      startRef.current(false);
      return true;
    };
    rec.onstart = () => {
      began = performance.now();
      if (mine()) setState("listening");
    };
    rec.onresult = (event) => {
      const said = spoken(event.results);
      if (!mine() || (!said && !heard.current)) return;
      heard.current = true;
      dictated.current = true;
      const value = append(typed, said);
      now.current.setText(value.slice(0, MAX_LEN));
      if (value.length > MAX_LEN) drop("recognized");
    };
    rec.onerror = (event) => {
      if (!mine()) return;
      if ((event.error === "aborted" || event.error === "no-speech") && again()) return;
      session.current = null;
      const problem = problemOf(event.error);
      // замолчал после сказанного — не ошибка: слова уже в поле
      if (heard.current && (!problem || problem === "not_recognized")) setState("recognized");
      // прервал сам браузер (микрофон заняла другая вкладка или программа): раньше кнопка гасла молча — «голос умер»
      else if (!problem) setState(byHand.current ? "stopped" : "not_recognized");
      else setState(problem);
    };
    rec.onend = () => {
      if (!mine()) return;
      if (again()) return;
      session.current = null;
      // браузер закончил сам и слов не прислал — говорим «не расслышал», а не гаснем молча
      setState(heard.current ? "recognized" : byHand.current ? "stopped" : "not_recognized");
    };
    session.current = rec;
    try {
      rec.start();
    } catch {
      drop("unsupported");
    }
  }, [drop]);

  const startRef = useRef(start);
  startRef.current = start;

  const stop = useCallback(() => {
    const rec = session.current;
    if (!rec) return;
    byHand.current = true;
    if (!heard.current && state === "starting") {
      drop("stopped"); // микрофон ещё не включился: говорить не начинали
      return;
    }
    // последние слова браузер пришлёт уже после остановки: принимаем их, пока человек сам не тронул поле
    setState(heard.current ? "recognized" : "stopped");
    try {
      rec.stop();
    } catch {
      interrupt();
    }
    window.setTimeout(() => {
      if (session.current === rec) interrupt();
    }, LAST_WORDS_MS);
  }, [drop, interrupt, state]);

  const toggle = useCallback(() => {
    if (on) stop();
    else start();
  }, [on, start, stop]);

  const typed = useCallback(
    (value: string) => {
      drop("off");
      if (!value.trim()) dictated.current = false; // стёр всё — это уже другая реплика
      now.current.setText(value);
    },
    [drop],
  );

  const finish = useCallback(() => {
    drop("off");
    const was = dictated.current;
    dictated.current = false;
    return was;
  }, [drop]);

  // ушёл на другой экран: поле на экранах банка одно на всех и само никуда не девается
  useEffect(() => interrupt, [pathname, interrupt]);

  // помощник отвечает (например, нажат вариант ответа) или отключён
  useEffect(() => {
    if (blocked) interrupt();
  }, [blocked, interrupt]);

  useEffect(() => {
    const hidden = () => {
      if (document.visibilityState === "hidden") interrupt();
    };
    document.addEventListener("visibilitychange", hidden);
    window.addEventListener("pagehide", interrupt);
    return () => {
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("pagehide", interrupt);
    };
  }, [interrupt]);

  useEffect(() => {
    if (state !== "starting") return;
    const timer = window.setTimeout(() => drop("no_permission"), START_MS);
    return () => window.clearTimeout(timer);
  }, [state, drop]);

  useEffect(() => {
    if (state !== "listening") return;
    const timer = window.setTimeout(interrupt, MAX_MS);
    return () => window.clearTimeout(timer);
  }, [state, interrupt]);

  // Esc — остановить запись; меню и панели под ним закроет следующее нажатие. Занялся чем-то ещё — открыл меню, журнал,
  // нажал плитку — запись остановлена: под открытой панелью микрофон не слушает
  useEffect(() => {
    if (!on) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      stop();
    };
    const onClick = (e: MouseEvent) => {
      const pressed = e.target instanceof Element ? e.target.closest("a, button, input, select, textarea, label, summary") : null;
      if (pressed && !field.current?.form?.contains(pressed)) interrupt();
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("click", onClick, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("click", onClick, true);
    };
  }, [on, stop, interrupt, field]);

  // сказанное видно целиком: поле растёт, а когда расти некуда — показывает последние слова
  useEffect(() => {
    const el = field.current;
    if (!el) return;
    if (!(typeof CSS !== "undefined" && CSS.supports?.("field-sizing", "content"))) {
      el.style.height = "auto";
      if (text) el.style.height = `${el.scrollHeight}px`;
    }
    if (session.current) el.scrollTop = el.scrollHeight;
  }, [field, text]);

  return { supported, state, on, toggle, stop, typed, finish };
}
