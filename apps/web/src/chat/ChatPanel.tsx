import { useNarrow } from "../components/useNarrow";
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Icon } from "../components/Icon";
import type { Option } from "../contracts/agent_response";
import { AttachButton, AttachmentChip, useAttachment } from "./Attachment";
import { t, tList } from "../texts";
import { useSession } from "../session/SessionProvider";
import { HandoffFeed, useHandoff } from "./Feedback";
import { DEFAULT_LIMIT, LengthNote, lengthOf } from "./limit";
import { ReplyHint, replyTo, SayLabelled, usedButtons, UsedButtons, type ReplyTo } from "./replyTo";
import { TurnView } from "./TurnView";
import { NOT_SENT, type ChatTurn } from "./useChat";
import { useVoice } from "../voice/useVoice";
import "./feed.css";
import { VoiceButton, VoiceLine } from "../voice/Voice";

interface ChatPanelProps {
  turns: ChatTurn[];
  busy: boolean;
  /** NOT_SENT — реплика не принята: текст остаётся в поле. */
  send: (text: string, optionId?: string, file?: File, voice?: boolean, label?: string) => Promise<void> | void;
  onBankChanged: () => void;
  suggestions?: string[];
  /** Над полем ввода, пока разговора нет: приветствие. */
  intro?: ReactNode;
  /** Под полем ввода, пока разговора нет: находки и последние операции. */
  below?: ReactNode;
  /** Начатая фраза из быстрого действия: встаёт в поле ввода один раз, ничего не отправляется. */
  draft?: string | null;
  takeDraft?: () => string | null;
  /** Предел сообщения для этого входа. */
  maxMessage?: number;
}

/**
 * Лист выше экрана: лента прокручена так, чтобы полоса действия была видна целиком, но не дальше верха листа — число и
 * получатель с глаз не уходят. Полоса видна и так — 0: держится начало реплики.
 */
export function stripTop(feed: HTMLElement, turn: HTMLElement): number {
  const view = feed.getBoundingClientRect();
  const at = (y: number) => feed.scrollTop + y - view.top;
  // Шаг с кодом: на виду вся форма — поле, «Подписать» и ссылки под ней («Прислать код ещё раз», «Назад»). Туда же
  // форму ставит сама карточка подписи: цель у ленты и у карточки одна, и итог не зависит от того, кто прокрутил последним.
  const code = turn.querySelector<HTMLElement>(".sign-card .code-entry");
  if (code) return at(code.getBoundingClientRect().bottom) + 8 - feed.clientHeight;
  const strip = turn.querySelector<HTMLElement>(".sign-card .p7-strip, .sign-card .button--sign");
  const sheet = strip?.closest<HTMLElement>(".sign-card");
  if (!strip || !sheet) return 0;
  const wanted = at(strip.getBoundingClientRect().bottom) + 8 - feed.clientHeight;
  return Math.min(wanted, at(sheet.getBoundingClientRect().top) - 8);
}

/**
 * Помощник на главном экране (docs/11, раздел 4): пока разговора нет — крупное поле «Что сделать?» с подсказками
 * по центру; есть разговор — лента ответов и поле ввода, закреплённое внизу.
 * Подписать можно только в карточке подписи — кнопкой и кодом; текст в чате ничего не подписывает.
 */
export function ChatPanel({ turns, busy, send, onBankChanged, suggestions, intro, below, draft, takeDraft, maxMessage = DEFAULT_LIMIT }: ChatPanelProps) {
  const inputId = useId();
  const input = useRef<HTMLTextAreaElement>(null);
  const feed = useRef<HTMLDivElement>(null);
  const [text, setText] = useState("");
  // длиннее предела — не уходит: текст остаётся в поле, под ним сказано, сколько лишнего
  const tooLong = lengthOf(text.trim()) > maxMessage;
  const [reply, setReply] = useState<ReplyTo | null>(null);
  const [dragging, setDragging] = useState(false);
  const attach = useAttachment();
  const narrow = useNarrow(); // на телефоне подсказка в поле короче: длинная переносилась на три строки
  const empty = turns.length === 0;
  const { api, session } = useSession();
  const answers = turns.filter((x) => x.answer);
  const lastAnswer = answers.length ? answers[answers.length - 1].answer : undefined;
  // сотрудник банка в том же разговоре: пока он на связи, реплики идут ему, а не помощнику
  const human = useHandoff(api.agent, session?.access_token ?? "", lastAnswer?.session_id, lastAnswer);
  const voice = useVoice({ field: input, text, setText, blocked: busy });
  const finishVoice = voice.finish;

  // Новая реплика — видна без прокрутки руками. Пока человек у нижнего края, лента держится за ним и когда
  // ответ дорастает: пришли шаги, загрузилась карточка подписи, раскрылся путь документа.
  const stick = useRef(true);
  // идёт разговор с сотрудником — у нижнего края стоят его слова, а не начало прошлого ответа
  const staff = useRef(false);
  staff.current = human.state.status === "waiting" || human.state.status === "active";
  const inner = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = feed.current;
    if (!el || !turns.length) return;
    stick.current = true;
    el.scrollTop = el.scrollHeight;
  }, [turns.length]);
  useEffect(() => {
    const el = feed.current;
    const content = inner.current;
    if (!el || !content || typeof ResizeObserver === "undefined") return;
    // отпускает ленту только человек — пальцем, колесом, клавишей. Прокрутка сама по себе не в счёт: когда выше
    // догружаются прежние карточки, браузер двигает ленту, и она оставалась на старой карточке (круг проверяющих 2, п. 19)
    let touched = 0;
    const onHand = () => {
      touched = Date.now();
    };
    const onScroll = () => {
      const low = el.scrollHeight - el.scrollTop - el.clientHeight < 160;
      if (low) stick.current = true;
      else if (Date.now() - touched < 900) stick.current = false;
    };
    // Ответ длиннее экрана — начало реплики остаётся наверху (видно, кто спросил и кто отвечает), как в
    // чат-помощниках; короткий — лента у нижнего края (круг 2: «разговор на телефоне прокручен до формы»).
    const observer = new ResizeObserver(() => {
      if (!stick.current || empty) return;
      const turnsNow = content.querySelectorAll<HTMLElement>(":scope > .turn");
      const lastTurn = turnsNow[turnsNow.length - 1];
      const bottom = el.scrollHeight - el.clientHeight;
      if (!lastTurn || staff.current) {
        el.scrollTop = bottom;
        return;
      }
      const gap = Math.max(16, parseFloat(getComputedStyle(content).paddingTop) || 0); // верх листа — на той же линии, что на главной
      const top = el.scrollTop + lastTurn.getBoundingClientRect().top - el.getBoundingClientRect().top - gap;
      el.scrollTop = Math.min(bottom, Math.max(0, top, stripTop(el, lastTurn)));
    });
    const HAND = ["wheel", "touchmove", "pointerdown", "keydown"] as const;
    for (const name of HAND) el.addEventListener(name, onHand, { passive: true });
    el.addEventListener("scroll", onScroll, { passive: true });
    observer.observe(content);
    return () => {
      for (const name of HAND) el.removeEventListener(name, onHand);
      el.removeEventListener("scroll", onScroll);
      observer.disconnect();
    };
  }, [empty]);

  useEffect(() => {
    const el = feed.current;
    if (!el || !staff.current) return;
    stick.current = true;
    el.scrollTop = el.scrollHeight;
  }, [human.state.status, human.state.messages.length]);

  function submit(e: FormEvent) {
    e.preventDefault();
    const message = text.trim();
    const file = attach.file ?? undefined;
    // с файлом счёта можно ничего не писать: «оплати» подразумевается
    if ((!message && !file) || busy) return;
    if (tooLong) return;
    const dictated = voice.finish();
    if (human.active && !file) {
      setText("");
      setReply(null);
      void human.say(message).catch(() => setText((now) => now || message));
      return;
    }
    // поле пустеет, только когда реплика уже стоит в ленте
    if (send(message, human.active ? undefined : reply?.optionId, file, dictated) === NOT_SENT) return;
    setText("");
    attach.clear();
    setReply(null);
  }

  const prefill = useCallback((value: string) => {
    finishVoice(); // подсказка заняла поле: запись остановлена, надиктованного в реплике больше нет
    setText(value);
    queueMicrotask(() => {
      const el = input.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(value.length, value.length);
    });
  }, [finishVoice]);

  /** Нажали кнопку с репликой, а ответ ещё идёт: реплика встаёт в поле, а не пропадает. */
  const say = useCallback(
    (value: string, label?: string) => {
      const taken = label ? send(value, undefined, undefined, undefined, label) : send(value);
      if (taken === NOT_SENT) prefill(value);
    },
    [send, prefill],
  );

  // Быстрое действие главного экрана открыло разговор с начатой фразой: она встаёт в поле, курсор — в конец.
  useEffect(() => {
    if (draft == null || !takeDraft) return;
    const value = takeDraft();
    if (value !== null) prefill(value);
  }, [draft, takeDraft, prefill]);

  // Вариант «Напишу сам» и кнопка «Начать заново» ничего не отправляют: курсор встаёт в поле ввода, человек
  // пишет сам. Заданный вопрос помощник помнит — следующая реплика станет ответом на него.
  const choose = useCallback(
    (o: Option) => {
      const wait = replyTo(o, turns);
      setReply(wait);
      if (wait) {
        queueMicrotask(() => input.current?.focus());
        return;
      }
      void send(o.label, o.id);
    },
    [turns, send],
  );
  // ушла другая реплика (подсказка, кнопка ответа) — ждать ответа на прежний вопрос больше нечего
  useEffect(() => setReply(null), [turns.length]);

  // Помощник отключён банком: разговор виден, поле ввода неактивно, банк работает как обычно.
  // Разговор ведёт сотрудник банка — писать ему можно и тогда, когда помощник выключен.
  const disabled = !human.active && turns.length > 0 && turns[turns.length - 1].answer?.refusal?.code === "assistant_disabled";
  const last = turns.length - 1;
  const chips = suggestions?.length ? suggestions : tList("chat.suggestions");

  const chipList = (
    <ul className="assistant__examples" aria-label={t("chat.suggestions_title")}>
      {chips.map((s) => (
        <li key={s}>
          <button type="button" className="chip" onClick={() => prefill(s)}>
            {s}
          </button>
        </li>
      ))}
    </ul>
  );

  const composer = (
    <form className="composer" data-hero={empty && !narrow ? "true" : undefined} onSubmit={submit}>
      {reply ? <ReplyHint reply={reply} onClear={() => setReply(null)} /> : null}
      <div className="composer__box">
        <label htmlFor={inputId} className="visually-hidden">
          {t("chat.input_label")}
        </label>
        <AttachButton onPick={attach.offer} disabled={busy || disabled} />
        <textarea
          id={inputId}
          ref={input}
          className="composer__input"
          rows={1}
          value={text}
          placeholder={disabled ? t("chat.disabled_input") : human.active ? t("handoff.placeholder", { name: human.state.operator }) : t("v4.ask_short")}
          disabled={disabled}
          aria-invalid={tooLong || undefined}
          onChange={(e) => voice.typed(e.target.value)}
          onPaste={(e) => {
            // снимок счёта из буфера обмена — вложение, а не текст
            const pasted = Array.from(e.clipboardData?.files ?? [])[0];
            if (pasted && attach.offer(pasted)) e.preventDefault();
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
        />
        <VoiceButton voice={voice} disabled={busy || disabled} />
        <button type="submit" className="composer__send" disabled={(!text.trim() && !attach.file) || busy || disabled || tooLong} aria-label={t("chat.send")} title={t("chat.send")}>
          <Icon name="arrow-up" size={20} />
        </button>
      </div>
      <VoiceLine voice={voice} />
      {attach.file ? <AttachmentChip file={attach.file} preview={attach.preview} onRemove={attach.clear} /> : null}
      {attach.problem ? (
        <p className="notice notice--warn" role="alert">
          {t(`chat.attach.problem_${attach.problem}`)}
        </p>
      ) : null}
      <LengthNote text={text} limit={maxMessage} />
    </form>
  );

  return (
    <section
      className="assistant"
      data-empty={empty ? "true" : undefined}
      data-dragging={dragging ? "true" : undefined}
      aria-labelledby="assistant-title"
      onDragOver={(e) => {
        if (!e.dataTransfer?.types?.includes("Files") || disabled) return;
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragging(false);
      }}
      onDrop={(e) => {
        if (!e.dataTransfer?.files?.length) return;
        e.preventDefault();
        setDragging(false);
        attach.offer(e.dataTransfer.files[0]);
      }}
    >
      <h2 id="assistant-title" className="visually-hidden">
        {t("chat.title")}
      </h2>

      <div className="assistant__scroll" ref={feed}>
        <div className="conv" ref={inner}>
          {empty ? (
            <div className="assistant__start">
              {intro}
              {narrow ? null : composer}
              {narrow ? null : chipList}
              {below}
            </div>
          ) : (
            turns.map((turn, i) => (
              <SayLabelled key={turn.key} value={say}>
              <UsedButtons value={usedButtons(turns, i)}>
              <TurnView
                turn={turn}
                busy={busy}
                past={i < last}
                withReplies={i === last && !disabled && human.state.status === "none"}
                onChoose={choose}
                onAsk={(value) => say(value)}
                onPrefill={prefill}
                onBankChanged={onBankChanged}
                onRetry={(failed) => void send(failed.text, failed.optionId, undefined, failed.voice, failed.label)}
                onCallHuman={human.state.status === "none" || human.state.status === "closed" ? human.call : undefined}
              />
              </UsedButtons>
              </SayLabelled>
            ))
          )}
          {empty ? null : <HandoffFeed chat={human} />}
        </div>
      </div>

      {empty && !narrow ? null : (
        <div className="assistant__composer">
          <div className="conv">
            {disabled ? (
              <p className="assistant__disabled" role="status">
                {t("chat.disabled_block")}
              </p>
            ) : null}
            {composer}
          </div>
        </div>
      )}
    </section>
  );
}
