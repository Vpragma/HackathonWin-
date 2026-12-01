import { createContext, useContext } from "react";
import type { ChatTurn } from "../chat/useChat";
import type { OverviewState } from "../screens/useBankOverview";

/**
 * Общее состояние каркаса: один разговор с помощником на все разделы банка и один обзор данных банка.
 * Помощник доступен отовсюду: `ask` отправляет реплику и открывает разговор, `draft` — открывает разговор
 * с начатой фразой в поле ввода (быстрые действия главного экрана ничего не отправляют сами).
 */
export interface ShellValue {
  turns: ChatTurn[];
  busy: boolean;
  /** voice — реплику надиктовали: пометка для журнала. NOT_SENT — не принята (идёт ответ): текст остаётся у человека. */
  send(text: string, optionId?: string, file?: File, voice?: boolean, label?: string): Promise<void> | void;
  /** Спросить из любого раздела: реплика уходит, открывается разговор с помощником. */
  ask(text: string, voice?: boolean): boolean | void;
  /** Открыть разговор с начатой фразой в поле ввода: человек допишет и отправит сам. */
  draft(text: string): void;
  /** Открыть разговор поверх страницы (в разделе «Помощник» он и так открыт). */
  openChat(): void;
  /** Начатая фраза, которую разговор подставит в поле ввода один раз. */
  pendingDraft: string | null;
  takeDraft(): string | null;
  overview: OverviewState;
  reloadOverview(): void;
  /** Что-то изменилось в банке (черновик, подпись, сброс демо): данные перечитываются. */
  bankChanged(): void;
  refreshKey: number;
  /** Сколько знаков помощник примет от этого входа. */
  maxMessage?: number;
}

export const ShellContext = createContext<ShellValue | null>(null);

export function useShell(): ShellValue {
  const ctx = useContext(ShellContext);
  if (!ctx) throw new Error("useShell вне каркаса приложения");
  return ctx;
}
