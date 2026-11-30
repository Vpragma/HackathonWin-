import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api/errors";
import type { PhoneMessage } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { formatTime } from "../format/date";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";

/** «482913» → «482 913»: крупно и по группам, чтобы человек перенёс код сам. */
export function groupCode(code: string): string {
  return code.length === 6 ? `${code.slice(0, 3)} ${code.slice(3)}` : code;
}

/** Текст SMS с кодом внутри: крупно и один раз. Банк кода в тексте не написал — код отдельной строкой. */
function PhoneText({ text, code }: { text: string; code?: string | null }) {
  const big = code ? (
    <b className="phone__code num" aria-label={`${t("phone.code_label")}: ${code}`}>
      {groupCode(code)}
    </b>
  ) : null;
  const at = code ? text.indexOf(code) : -1;
  if (!code || at < 0)
    return (
      <>
        <p className="phone__text">
          <BankText value={text} />
        </p>
        {big ? <p className="phone__text">{big}</p> : null}
      </>
    );
  return (
    <p className="phone__text">
      <BankText value={text.slice(0, at)} />
      {big}
      <BankText value={text.slice(at + code.length)} />
    </p>
  );
}

/**
 * Окно «телефон» (work/DESIGN.md, 6.4): в демо так приходит SMS. Это «другое устройство»: читает сообщения
 * банка только с phone_token, сам код никуда не передаёт и в поле ввода не подставляет.
 * Свёрнутое — короткая вкладка с числом новых сообщений; новое сообщение раскрывает окно,
 * через полминуты оно сворачивается само.
 */
export function PhoneWindow({ pollMs = 1500, collapseMs = 30_000 }: { pollMs?: number; collapseMs?: number }) {
  const { api, session, phoneUntil } = useSession();
  const [messages, setMessages] = useState<PhoneMessage[]>([]);
  const [open, setOpen] = useState(false);
  const [unseen, setUnseen] = useState(0);
  const lastId = useRef<string | undefined>(undefined);
  const phoneToken = session?.phone_token;

  useEffect(() => {
    // Слушаем банк только пока человек ждёт код: после нажатия «Подписать» и до конца срока кода.
    if (!phoneToken || phoneUntil <= Date.now()) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      if (Date.now() > phoneUntil) return;
      try {
        const fresh = await api.bank.phoneMessages(phoneToken, lastId.current);
        if (!stopped && fresh.length) {
          lastId.current = fresh[fresh.length - 1].id;
          setMessages((all) => [...all, ...fresh].slice(-5));
          setOpen(true);
          setUnseen(0);
        }
      } catch (err) {
        // Телефон молчит, если банк не ответил; пропуск истёк — им займётся основной экран.
        if (err instanceof ApiError && err.isUnauthorized) stopped = true;
      }
      if (!stopped) timer = setTimeout(tick, pollMs);
    };
    void tick();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [api, phoneToken, pollMs, phoneUntil]);

  const latest = messages[messages.length - 1];

  // код больше не ждут (подписали, передумали, код не годится) — окно сворачивается и не закрывает итог
  useEffect(() => {
    if (phoneUntil <= Date.now()) setOpen(false);
  }, [phoneUntil]);

  useEffect(() => {
    if (!open || !latest) return;
    const timer = setTimeout(() => setOpen(false), collapseMs);
    return () => clearTimeout(timer);
  }, [open, latest, collapseMs]);

  // Пока окно свёрнуто, новые сообщения считаются; раскрыли — счётчик обнулился.
  const seenCount = useRef(0);
  useEffect(() => {
    if (open) {
      seenCount.current = messages.length;
      setUnseen(0);
    } else {
      setUnseen(Math.max(0, messages.length - seenCount.current));
    }
  }, [open, messages.length]);

  // Сообщений нет — «телефона» на экране нет: он нужен, только когда банк прислал код (запись человека 16:20, п. 13)
  if (!latest) return null;

  return (
    <aside className="phone" data-has={latest ? "true" : undefined} data-open={open ? "true" : undefined} aria-label={t("phone.demo_title")}>
      <button type="button" className="phone__head" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <Icon name="phone" size={18} />
        <span className="phone__title">{t("phone.demo_title")}</span>
        {!open && unseen > 0 ? <span className="phone__count num">{t("phone.new_count", { count: String(unseen) })}</span> : null}
        {!open && unseen === 0 && !latest ? <span className="phone__count">{t("phone.empty")}</span> : null}
        {open && latest ? (
          <time className="phone__time num" dateTime={latest.received_at}>
            {formatTime(latest.received_at)}
          </time>
        ) : null}
      </button>
      {open ? (
        <div className="phone__body" aria-live="polite">
          {latest ? (
            <div className="phone__message">
              <p className="phone__sender">
                <BankText value={latest.sender} />
              </p>
              <PhoneText text={latest.text} code={latest.code} />
            </div>
          ) : (
            <p className="phone__empty">{t("phone.empty")}</p>
          )}
          <p className="phone__hint">{t("phone.hint")}</p>
        </div>
      ) : null}
    </aside>
  );
}
