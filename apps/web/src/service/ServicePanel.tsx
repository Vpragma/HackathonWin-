import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { t } from "../texts";

/** Что открыто в служебной панели слева (work/DESIGN.md, 6А): пульт сбоев, журнал запроса, «Что видела модель». */
export type PanelState = { kind: "faults" } | { kind: "journal"; traceId: string } | { kind: "model"; traceId: string } | null;

interface PanelContextValue {
  panel: PanelState;
  open(p: Exclude<PanelState, null>): void;
  close(): void;
}

const PanelContext = createContext<PanelContextValue>({ panel: null, open: () => undefined, close: () => undefined });

export function PanelProvider({ children }: { children: ReactNode }) {
  const [panel, setPanel] = useState<PanelState>(null);
  const opener = useRef<HTMLElement | null>(null);
  const open = useCallback((p: Exclude<PanelState, null>) => {
    opener.current = document.activeElement as HTMLElement | null;
    setPanel(p);
  }, []);
  const close = useCallback(() => {
    setPanel(null);
    // Фокус возвращается на кнопку, которая открыла панель.
    queueMicrotask(() => opener.current?.focus());
  }, []);
  const value = useMemo(() => ({ panel, open, close }), [panel, open, close]);
  return <PanelContext.Provider value={value}>{children}</PanelContext.Provider>;
}

export function usePanel(): PanelContextValue {
  return useContext(PanelContext);
}

/**
 * Служебная панель слева поверх колонки банка: белая, заголовок на полосе «ночью» — видно, что это инструмент,
 * а не часть банка. Колонка помощника справа остаётся видна. Esc и крестик закрывают.
 */
export function ServicePanel({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <section className="service-panel p7-scope" role="dialog" aria-modal="false" aria-label={title} tabIndex={-1} ref={ref}>
      <header className="service-panel__head">
        <h2 className="service-panel__title">{title}</h2>
        <button type="button" className="service-panel__close" aria-label={t("a11y.close_dialog")} onClick={onClose}>
          <span aria-hidden="true">×</span>
        </button>
      </header>
      <div className="service-panel__body">{children}</div>
    </section>
  );
}
