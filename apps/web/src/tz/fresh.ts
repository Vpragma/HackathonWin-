// Помощник — заметная новая функция (запись человека 02.12 07:40, В): что посетитель уже видел. Это не пропуск и не
// данные клиента — только отметки «открывал вкладку», «прошёл знакомство», «уже разговаривал»; живут в этом браузере.

export type Mark = "opened" | "intro" | "talked";

const KEY = (m: Mark) => `tz.assistant.${m}`;

export function seen(m: Mark): boolean {
  try {
    return localStorage.getItem(KEY(m)) === "1";
  } catch {
    return true; // хранилища нет — не навязываем знакомство на каждом экране
  }
}

export function mark(m: Mark): void {
  try {
    localStorage.setItem(KEY(m), "1");
  } catch {
    // хранилище недоступно — отметка живёт до перезагрузки
  }
}
