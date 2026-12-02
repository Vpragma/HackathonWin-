// «← К разговору» в шапке раздела, открытого из окна помощника (запись 02.12 11:15): функция возврата или null.
// Отдельный файл, чтобы экраны (ui.tsx) знали о ней без цикла импортов с TzApp.
import { createContext, useContext } from "react";

export const BackChat = createContext<(() => void) | null>(null);

export function useBackChat(): (() => void) | null {
  return useContext(BackChat);
}
