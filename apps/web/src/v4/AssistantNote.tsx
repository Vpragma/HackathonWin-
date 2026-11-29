import { useShell } from "../shell/ShellContext";

/**
 * Голос помощника на экранах банка (круг 2: «платежи и аналитика выглядят обычным банком, помощника не видно»):
 * одна фраза от первого лица и кнопка-вопрос — продолжение разговора. Цифры в фразе — из данных банка на экране.
 */
export function AssistantNote({ text, ask, askLabel }: { text: string; ask?: string; askLabel?: string }) {
  const { ask: send } = useShell();
  return (
    <aside className="note4">
      <p className="note4__text">{text}</p>
      {ask && askLabel ? (
        <button type="button" className="note4__ask" onClick={() => send(ask)}>
          {askLabel}
        </button>
      ) : null}
    </aside>
  );
}
