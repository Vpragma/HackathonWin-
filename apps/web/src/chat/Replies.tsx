import { useEffect, useRef, useState } from "react";
import { t } from "../texts";

/**
 * Подсказки под ответом. Видны целиком или не видны: обрезок их рамки над полем ввода выглядел сломанным блоком (слепая
 * проверка «Листа», п. 9). Спрятанные только прозрачны — с клавиатуры и вслух доступны, прокрутили — стоят на месте.
 */
export function Replies({ items, onAsk }: { items: string[]; onAsk: (text: string) => void }) {
  const list = useRef<HTMLUListElement>(null);
  const [cut, setCut] = useState(false);
  useEffect(() => {
    const el = list.current;
    if (!el || typeof IntersectionObserver === "undefined") return undefined;
    const observer = new IntersectionObserver(
      ([entry]) => {
        const view = entry.rootBounds;
        const box = entry.boundingClientRect;
        setCut(Boolean(view && entry.isIntersecting && box.bottom > view.bottom + 1 && box.height < view.height));
      },
      { root: el.closest(".assistant__scroll"), threshold: [0, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99, 1] },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [items.length]);
  return (
    <ul ref={list} className="replies" data-cut={cut ? "true" : undefined} aria-label={t("v6.replies.title")}>
      {items.map((text) => (
        <li key={text}>
          <button type="button" className="reply" onClick={() => onAsk(text)}>
            {text}
          </button>
        </li>
      ))}
    </ul>
  );
}
