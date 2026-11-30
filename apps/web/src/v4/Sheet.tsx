import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { t } from "../texts";

/**
 * Лист снизу — подробности на телефоне (запись человека 30.11, 19:05): «Почему так?», ход работы, все реквизиты, длинный
 * ответ целиком. В ленте остаётся суть, а не развёрнутые пояснения. Закрывается крестиком, нажатием мимо и Esc; фокус
 * возвращается на кнопку, которая лист открыла. Живёт внутри каркаса: цвета и цифры — те же, что на экране.
 */
export function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    box.current?.focus({ preventScroll: true });
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close.current();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      opener?.focus?.({ preventScroll: true });
    };
  }, []);
  return createPortal(
    <div
      className="sheet"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <section className="sheet__box" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={box}>
        <header className="sheet__head">
          <h2 className="sheet__title">{title}</h2>
          <button type="button" className="sheet__close" aria-label={t("a11y.close_dialog")} onClick={onClose}>
            <span aria-hidden="true">×</span>
          </button>
        </header>
        <div className="sheet__body">{children}</div>
      </section>
    </div>,
    document.querySelector(".app4") ?? document.body,
  );
}
