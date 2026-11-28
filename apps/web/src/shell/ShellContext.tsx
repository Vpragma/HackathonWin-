import { createContext, useContext } from "react";
import type { ChatTurn } from "../chat/useChat";
import type { OverviewState } from "../screens/useBankOverview";

/**
 * Общее состояние каркаса: один разговор с помощником на все разделы банка и один обзор данных банка.
 * Помощник доступен отовсюду: `ask` отправляет реплику и открывает главный экран с разговором.
 */
export interface ShellValue {
  turns: ChatTurn[];
  busy: boolean;
  send(text: string, optionId?: string): Promise<void> | void;
  /** Спросить из любого раздела: реплика уходит, открывается разговор на главном экране. */
  ask(text: string): void;
  overview: OverviewState;
  reloadOverview(): void;
  /** Что-то изменилось в банке (черновик, подпись, сброс демо): данные перечитываются. */
  bankChanged(): void;
  refreshKey: number;
}

export const ShellContext = createContext<ShellValue | null>(null);

export function useShell(): ShellValue {
  const ctx = useContext(ShellContext);
  if (!ctx) throw new Error("useShell вне каркаса приложения");
  return ctx;
}
