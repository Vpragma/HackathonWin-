import { useLayoutEffect, type RefObject } from "react";

/**
 * Пузырь по самой длинной строке, а не по ширине до переноса: у блока с перенесённым текстом справа оставалась пустота
 * («слева 17 px, справа 121»). Меряются сами строки; без измерений (тесты без раскладки) ширина остаётся как есть.
 */
export function useFitLines(ref: RefObject<HTMLElement | null>, text: string): void {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const fit = () => {
      el.style.width = "";
      let rects: DOMRect[] = [];
      try {
        const range = document.createRange();
        range.selectNodeContents(el);
        rects = Array.from(range.getClientRects()).filter((r) => r.width > 0);
      } catch {
        return;
      }
      if (!rects.length) return;
      const style = getComputedStyle(el);
      const lines = Math.max(...rects.map((r) => r.right)) - Math.min(...rects.map((r) => r.left));
      el.style.width = `${Math.ceil(lines + parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)) + 1}px`;
    };
    fit();
    // типограф ставит неразрывные пробелы сразу после показа, шрифт может догрузиться — строки меняются
    const later = window.setTimeout(fit, 80);
    window.addEventListener("resize", fit);
    void document.fonts?.ready.then(fit);
    return () => {
      window.clearTimeout(later);
      window.removeEventListener("resize", fit);
    };
  }, [ref, text]);
}
