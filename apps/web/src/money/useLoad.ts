import { useCallback, useEffect, useState } from "react";
import { ApiError, type Api } from "../api";
import { useSession } from "../session/SessionProvider";

export type Load<T> = { status: "loading" } | { status: "error" } | { status: "ready"; data: T };

/**
 * Чтение у банка для экрана: пропуск — из сессии, истёкший пропуск ведёт на вход, ошибка показывается честно
 * с кнопкой «Повторить». `deps` — от чего зависит запрос (период, слово отбора).
 */
export function useLoad<T>(fetcher: (api: Api, token: string) => Promise<T>, deps: readonly unknown[]): { state: Load<T>; reload: () => void } {
  const { api, session, expire } = useSession();
  const [state, setState] = useState<Load<T>>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const token = session?.access_token ?? "";

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    setState((prev) => (prev.status === "ready" ? prev : { status: "loading" }));
    fetcher(api, token).then(
      (data) => {
        if (!cancelled) setState({ status: "ready", data });
      },
      (error: unknown) => {
        if (cancelled) return;
        if (error instanceof ApiError && error.isUnauthorized) {
          expire();
          return;
        }
        setState({ status: "error" });
      },
    );
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, token, expire, attempt, ...deps]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  return { state, reload };
}
