import { useEffect, type RefObject } from "react";

/** Лист A4 без полей печати (passport-print.css, @page), в точках при 96 dpi: 210×297 мм минус 12 мм с каждой стороны. */
const SHEET = { width: 703, height: 1025 };

/** Мельче 9 пунктов не печатаем (круг 2, п. 17: «текст не прочитать без лупы»): 14 px × 0,86 = 12 px = 9 pt. */
export const MIN_SCALE = 0.86;

/**
 * Во сколько раз ужать, чтобы содержимое вошло в один лист: 1 — входит и так. Не входит и самым мелким читаемым —
 * тоже 1: листов будет больше, но прочитать можно каждый.
 */
export function sheetScale(fits: (scale: number) => boolean): number {
  for (let scale = 1; scale >= MIN_SCALE - 0.001; scale = Math.round((scale - 0.02) * 100) / 100) {
    if (fits(scale)) return scale;
  }
  return 1;
}

/**
 * Печать страницы одним листом (круг живых проверяющих, А5). Перед печатью содержимое раскладывается по ширине листа и
 * меряется; чуть длиннее листа — ужимается целиком, намного длиннее — печатается на двух. После печати экран прежний.
 */
export function useOneSheet(ref: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    const root = document.documentElement;
    const before = () => {
      const el = ref.current;
      if (!el) return;
      root.dataset.sheet = "true";
      // ужатое содержимое переносится иначе: строки шире — страница короче; меряем на каждом шаге
      const scale = sheetScale((value) => {
        el.style.setProperty("--sheet-zoom", String(value));
        return el.getBoundingClientRect().height <= SHEET.height;
      });
      el.style.setProperty("--sheet-zoom", String(scale));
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
