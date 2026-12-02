import { useLayoutEffect, useState } from "react";
import { flushSync } from "react-dom";
import { useLocation } from "react-router";

let opened: HTMLElement | null = null; // окно, из которого раскрыт экран
let returning = false; // разговор возвращается к окну: не прокручивать его в конец

export function reducedMotion(): boolean {
  return Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
}

function level(path: string, tabs: ReadonlySet<string>): number {
  return tabs.has(path) ? 0 : path.split("/").filter(Boolean).length;
}

/** Адрес и навигация обновляются сразу. Браузер снимает содержимое экранов по обе стороны перехода:
 *  между вкладками — сменой без сдвига, вглубь (настройки, карточка, выписка) — наездом справа, назад — обратно. */
export function useTabTransition(paths: ReadonlySet<string>) {
  const location = useLocation();
  const [shown, setShown] = useState(location);
  const changed = location.pathname !== shown.pathname;
  const from = level(shown.pathname, paths);
  const to = level(location.pathname, paths);
  const type = to > from ? "tz-push" : to < from ? "tz-pop" : "tz-tab";
  const animate =
    changed &&
    Boolean(document.startViewTransition) &&
    CSS.supports("selector(:active-view-transition-type(tz-tab))") &&
    !reducedMotion();

  useLayoutEffect(() => {
    if (location === shown) return;
    if (!animate) {
      setShown(location);
      return;
    }
    let cancelled = false;
    document.startViewTransition({
      types: [type],
      update: () => {
        if (!cancelled) flushSync(() => setShown(location));
      },
    });
    return () => {
      cancelled = true;
    };
  }, [location, shown, animate, type]);

  return animate ? shown : location;
}

/** Окно в ответе → полный экран раздела. */
export function openWindow(win: HTMLElement | null, go: () => void): void {
  opened = win;
  go();
}

/** Экран раздела → назад в разговор, в то же окно. */
export function backToWindow(go: () => void): void {
  returning = true;
  go();
  requestAnimationFrame(() => {
    if (opened?.isConnected) opened.scrollIntoView({ block: "center" });
  });
  window.setTimeout(() => {
    returning = false;
  }, 600);
}

/** Разговор возвращается к окну — свою прокрутку в конец он не делает. */
export function isReturning(): boolean {
  return returning;
}
