import { useEffect, type RefObject } from "react";

/** Лист A4 без полей печати (passport-print.css, @page), в точках при 96 dpi: 210×297 мм минус 12 мм с каждой стороны. */
const SHEET = { width: 703, height: 1025 };

/** Во сколько раз ужать, чтобы всё содержимое вошло в один лист: от 1 (и так входит) до 0,4. */
export function sheetScale(height: number, limit: number = SHEET.height): number {
  if (height <= limit || height <= 0) return 1;
  return Math.max(0.4, Math.floor((limit / height) * 100) / 100);
}

/**
 * Печать страницы одним листом (круг живых проверяющих, А5). Перед печатью содержимое раскладывается по ширине листа и
 * меряется; длиннее листа — ужимается целиком, а не режется на страницы. После печати экран прежний.
 */
export function useOneSheet(ref: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    const root = document.documentElement;
    const before = () => {
      const el = ref.current;
      if (!el) return;
      root.dataset.sheet = "true";
      el.style.setProperty("--sheet-zoom", "1");
      for (let i = 0; i < 4; i += 1) {
        const now = Number(el.style.getPropertyValue("--sheet-zoom")) || 1;
        // ужатое содержимое переносится иначе: строки шире — страница короче; меряем после каждого шага
        const height = el.getBoundingClientRect().height;
        if (height <= SHEET.height) break;
        el.style.setProperty("--sheet-zoom", String(Math.max(0.4, Math.floor(now * sheetScale(height) * 100) / 100)));
      }
    };
    const after = () => {
      delete root.dataset.sheet;
      ref.current?.style.removeProperty("--sheet-zoom");
    };
    window.addEventListener("beforeprint", before);
    window.addEventListener("afterprint", after);
    return () => {
      window.removeEventListener("beforeprint", before);
      window.removeEventListener("afterprint", after);
      after();
    };
  }, [ref]);
}
