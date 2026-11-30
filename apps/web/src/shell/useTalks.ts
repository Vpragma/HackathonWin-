import { useCallback, useEffect, useRef, useState } from "react";
import type { AgentApi, HumanNews, RecentTalk } from "../api/agent";
import { ApiError } from "../api/errors";

// Разговоры клиента вне ленты (круг 2 проверяющих, находка 47): ответ сотрудника банка виден, где бы человек ни был, а прежний
// разговор можно найти и открыть — и после «Нового разговора», и после перезагрузки страницы.

/** Пока ответ сотрудника может прийти, новости спрашиваются раз в столько. Обращений нет — не спрашиваются вовсе. */
export const NEWS_POLL_MS = 8000;

const NONE: HumanNews = { items: [], unread: 0, open: false };

export interface TalksNews {
  /** Ответы сотрудника, которых на экране сейчас нет. */
  items: HumanNews["items"];
  unread: number;
  reload: () => void;
}

/**
 * Новости от сотрудника банка. `current` — разговор, открытый на экране прямо сейчас: его сообщения и так видны, в уведомление
 * они не идут. Пульта в этом запуске нет — 404, спрашивать некого.
 */
export function useHumanNews(agent: AgentApi, token: string, refreshKey: unknown, current: string | null): TalksNews {
  const [news, setNews] = useState<HumanNews>(NONE);
  const off = useRef(false);

  const ask = useCallback(async () => {
    if (!token || off.current) return;
    try {
      const got = await agent.humanNews(token);
      setNews((old) => (JSON.stringify(old) === JSON.stringify(got) ? old : got));
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) off.current = true;
    }
  }, [agent, token]);

  useEffect(() => {
    off.current = false;
    setNews(NONE);
  }, [agent, token]);
  // вход, ответ помощника, другой разговор — новости могли измениться
  useEffect(() => {
    void ask();
  }, [ask, refreshKey, current]);
  const watch = news.open || news.unread > 0;
  useEffect(() => {
    if (!watch) return undefined;
    const timer = window.setInterval(() => void ask(), NEWS_POLL_MS);
    return () => window.clearInterval(timer);
  }, [watch, ask]);
  // вернулись на вкладку — спросить сразу, а не через восемь секунд
  useEffect(() => {
    const back = () => {
      if (document.visibilityState === "visible") void ask();
    };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, [ask]);

  const items = news.items.filter((n) => n.session_id !== current);
  return { items, unread: items.reduce((sum, n) => sum + n.unread, 0), reload: () => void ask() };
}

/** Недавние разговоры с сервера: список переживает «Новый разговор», перезагрузку и другую вкладку. */
export function useRecentTalks(agent: AgentApi, token: string, refreshKey: unknown): RecentTalk[] | null {
  const [items, setItems] = useState<RecentTalk[] | null>(null);
  useEffect(() => {
    if (!token) {
      setItems(null);
      return undefined;
    }
    let alive = true;
    agent.recentTalks(token).then(
      (got) => alive && setItems(got.items),
      () => undefined, // списка нет — останутся разговоры этой вкладки
    );
    return () => {
      alive = false;
    };
  }, [agent, token, refreshKey]);
  return items;
}
