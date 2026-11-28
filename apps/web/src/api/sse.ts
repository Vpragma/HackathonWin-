// Разбор потока Server-Sent Events из ответа fetch. EventSource не подходит: запрос — POST с заголовком
// Authorization (CONTRACTS.md, раздел 6). Формат — по спецификации WHATWG: строки event:, data:, id:,
// пустая строка завершает событие, строки с «:» в начале — комментарии.

export interface SseEvent {
  event: string;
  data: string;
  id?: string;
}

export interface SseResult {
  /** Поток закончился сам (сервер закрыл соединение), а не оборвался ошибкой сети. */
  closed: boolean;
  /** Последний полученный id — по нему понятно, докуда дошли. */
  lastId?: string;
}

/** Разбирает текст потока по кускам; возвращает готовые события, хвост держит до следующего куска. */
export class SseParser {
  private buffer = "";
  private event = "";
  private data: string[] = [];
  private id: string | undefined;

  push(chunk: string): SseEvent[] {
    this.buffer += chunk;
    const out: SseEvent[] = [];
    let nl: number;
    while ((nl = this.findLineEnd()) >= 0) {
      const line = this.buffer.slice(0, nl);
      const skip = this.buffer[nl] === "\r" && this.buffer[nl + 1] === "\n" ? 2 : 1;
      this.buffer = this.buffer.slice(nl + skip);
      const ev = this.line(line);
      if (ev) out.push(ev);
    }
    return out;
  }

  // Конец потока: незавершённое событие (без пустой строки) не считается полученным — его просто нет.

  private findLineEnd(): number {
    const n = this.buffer.indexOf("\n");
    const r = this.buffer.indexOf("\r");
    if (r >= 0 && (n < 0 || r < n)) {
      // «\r» в самом конце куска может оказаться началом «\r\n» — ждём следующий кусок.
      if (r === this.buffer.length - 1) return -1;
      return r;
    }
    return n;
  }

  private line(line: string): SseEvent | null {
    if (line === "") {
      if (this.data.length === 0) {
        this.event = "";
        return null;
      }
      const ev: SseEvent = { event: this.event || "message", data: this.data.join("\n") };
      if (this.id !== undefined) ev.id = this.id;
      this.event = "";
      this.data = [];
      return ev;
    }
    if (line.startsWith(":")) return null;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") this.event = value;
    else if (field === "data") this.data.push(value);
    else if (field === "id" && !value.includes("\0")) this.id = value;
    return null;
  }
}

/** Читает поток до конца и отдаёт события по одному. Обрыв сети — исключение, его ловит вызывающий. */
export async function readSse(
  body: ReadableStream<Uint8Array>,
  onEvent: (ev: SseEvent) => void,
  signal?: AbortSignal,
): Promise<SseResult> {
  const reader = body.getReader();
  const decoder = new TextDecoder("utf-8");
  const parser = new SseParser();
  let lastId: string | undefined;
  const abort = () => void reader.cancel().catch(() => undefined);
  signal?.addEventListener("abort", abort, { once: true });
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      for (const ev of parser.push(decoder.decode(value, { stream: true }))) {
        if (ev.id !== undefined) lastId = ev.id;
        onEvent(ev);
      }
    }
    for (const ev of parser.push(decoder.decode())) {
      if (ev.id !== undefined) lastId = ev.id;
      onEvent(ev);
    }
    return { closed: true, lastId };
  } finally {
    signal?.removeEventListener("abort", abort);
    reader.releaseLock();
  }
}

/** Строит текст потока — для заглушки помощника и тестов. */
export function formatSse(events: SseEvent[]): string {
  return events
    .map((e) => {
      const lines = [];
      if (e.id !== undefined) lines.push(`id: ${e.id}`);
      lines.push(`event: ${e.event}`);
      for (const d of e.data.split("\n")) lines.push(`data: ${d}`);
      return `${lines.join("\n")}\n\n`;
    })
    .join("");
}
