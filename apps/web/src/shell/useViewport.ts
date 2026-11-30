import { useEffect } from "react";

/** Насколько видимое окно должно стать ниже, чтобы считать, что открыта клавиатура, а не панель браузера. */
const KEYBOARD = 120;

/**
 * Высота каркаса — по видимому окну: клавиатура и панели встроенного браузера (Telegram, снимок 16 круга проверяющих) не
 * закрывают поле ввода и вкладки. Открыта клавиатура — вкладки прячутся, поле стоит прямо над ней.
 */
export function useViewport(): void {
  useEffect(() => {
    const view = window.visualViewport;
    const root = document.documentElement;
    if (!view) return;
    const fit = () => {
      if (view.scale > 1.01) return; // человек увеличил страницу пальцами — высоту не трогаем
      root.style.setProperty("--app-h", `${Math.round(view.height)}px`);
      const hidden = window.innerHeight - view.height;
      const opened = hidden > KEYBOARD && root.dataset.keyboard !== "true";
      if (hidden > KEYBOARD) root.dataset.keyboard = "true";
      else delete root.dataset.keyboard;
      // клавиатура только что открылась: то, во что печатают, остаётся на экране вместе со своей кнопкой
      if (opened) requestAnimationFrame(() => document.activeElement?.closest(".code-entry")?.scrollIntoView?.({ block: "end" }));
      if (view.offsetTop > 0) window.scrollTo(0, 0);
    };
    fit();
    view.addEventListener("resize", fit);
    view.addEventListener("scroll", fit);
    return () => {
      view.removeEventListener("resize", fit);
      view.removeEventListener("scroll", fit);
      root.style.removeProperty("--app-h");
      delete root.dataset.keyboard;
    };
  }, []);
}
