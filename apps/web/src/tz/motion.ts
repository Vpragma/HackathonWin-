import { useLayoutEffect, useState } from "react";
import { flushSync } from "react-dom";
import { useLocation } from "react-router";

let opened: HTMLElement | null = null; // окно, из которого раскрыт экран
let returning = false; // разговор возвращается к окну: не прокручивать его в конец

export function reducedMotion(): boolean {
  return Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
}

/** Адрес и навигация обновляются сразу. Браузер снимает содержимое вкладок по обе стороны перехода. */
export function useTabTransition(paths: ReadonlySet<string>) {
  const location = useLocation();
  const [shown, setShown] = useState(location);
  const isTabChange = location.pathname !== shown.pathname && paths.has(location.pathname) && paths.has(shown.pathname);
  const animate =
    isTabChange &&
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
      types: ["tz-tab"],
      update: () => {
        if (!cancelled) flushSync(() => setShown(location));
      },
    });
    return () => {
      cancelled = true;
    };
  }, [location, shown, animate]);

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
