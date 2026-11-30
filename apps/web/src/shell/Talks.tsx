import { useEffect, useState } from "react";
import type { RecentTalk } from "../api/agent";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { formatDate, formatTime } from "../format/date";
import { useSession } from "../session/SessionProvider";
import { hasText, t } from "../texts";
import { Sheet } from "../v4/Sheet";
import type { TalksNews } from "./useTalks";
import "./talks.css";

/** «Ответил сотрудник банка» — строкой над любым экраном, с переходом в тот разговор (находка 47). */
export function HumanNotice({ news, busy, onOpen }: { news: TalksNews; busy: boolean; onOpen: (sessionId: string) => void }) {
  const first = news.items[0];
  if (!first) return null;
  return (
    <div className="human-notice" role="status" aria-live="polite">
      <span className="human-notice__icon" aria-hidden="true">
        <Icon name="user" size={20} />
      </span>
      <p className="human-notice__text">
        <b className="human-notice__title">{news.unread > 1 ? t("talks.answered_many", { count: String(news.unread) }) : t("talks.answered")}</b>
        {first.text ? (
          <span className="human-notice__line">
            <BankText value={first.operator ? t("talks.line", { name: first.operator, text: first.text }) : first.text} />
          </span>
        ) : null}
      </p>
      <button type="button" className="button button--secondary button--sm human-notice__go" disabled={busy} onClick={() => onOpen(first.session_id)}>
        {t("talks.open")}
      </button>
    </div>
  );
}

/** Одна строка о разговоре: когда и говорит ли в нём сотрудник. */
export function talkMeta(talk: RecentTalk, current: boolean): string {
  if (current) return t("talks.current");
  const human = `talks.human.${talk.human}`;
  return [t("sign.path_time", { date: formatDate(talk.at), time: formatTime(talk.at) }), talk.human !== "none" && hasText(human) ? t(human) : ""].filter(Boolean).join(", ");
}

/** Недавние разговоры листом — на телефоне, из меню профиля. Список спрашивается, когда лист открыт. */
export function RecentSheet({ current, onOpen, onClose }: { current: string | null; onOpen: (sessionId: string) => void; onClose: () => void }) {
  const { api, session } = useSession();
  const token = session?.access_token ?? "";
  const [items, setItems] = useState<RecentTalk[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    setFailed(false);
    api.agent.recentTalks(token).then(
      (got) => alive && setItems(got.items),
      () => alive && setFailed(true),
    );
    return () => {
      alive = false;
    };
  }, [api, token, attempt]);
  return (
    <Sheet title={t("talks.recent")} onClose={onClose}>
      {failed ? (
        <div className="notice notice--danger" role="alert">
          <p>{t("talks.failed")}</p>
          <button type="button" className="button button--secondary button--sm" onClick={() => setAttempt((n) => n + 1)}>
            {t("actions.retry")}
          </button>
        </div>
      ) : items === null ? (
        <p role="status">{t("a11y.loading")}</p>
      ) : items.length === 0 ? (
        <p className="sheet__text">{t("talks.empty")}</p>
      ) : (
        <ul className="talks">
          {items.map((talk) => (
            <li key={talk.session_id}>
              <button
                type="button"
                className="talks__row"
                aria-current={talk.session_id === current ? "true" : undefined}
                onClick={() => {
                  onClose();
                  onOpen(talk.session_id);
                }}
              >
                <span className="talks__title">
                  <BankText value={talk.title} />
                </span>
                <span className="talks__meta num">{talkMeta(talk, talk.session_id === current)}</span>
                {talk.unread && talk.session_id !== current ? (
                  <span className="talks__unread num" aria-label={t("talks.unread", { count: String(talk.unread) })}>
                    {talk.unread}
                  </span>
                ) : null}
              </button>
            </li>
          ))}
        </ul>
      )}
    </Sheet>
  );
}
