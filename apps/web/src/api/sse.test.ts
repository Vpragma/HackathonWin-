import { describe, expect, it } from "vitest";
import { formatSse, readSse, SseParser, type SseEvent } from "./sse";

function streamOf(chunks: (string | Uint8Array)[], failAfter = false): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  let i = 0;
  return new ReadableStream({
    pull(controller) {
      if (i < chunks.length) {
        const c = chunks[i++];
        controller.enqueue(typeof c === "string" ? enc.encode(c) : c);
      } else if (failAfter) {
        controller.error(new TypeError("network error"));
      } else {
        controller.close();
      }
    },
  });
}

describe("разбор потока SSE", () => {
  it("собирает события, разрезанные в любом месте, с \\n и \\r\\n", () => {
    const text = 'id: 1\nevent: state\ndata: {"state":"planning"}\n\nid: 2\r\nevent: plan\r\ndata: {"plan":[]}\r\n\r\n';
    for (let cut = 1; cut < text.length; cut++) {
      const p = new SseParser();
      const got = [...p.push(text.slice(0, cut)), ...p.push(text.slice(cut))];
      expect(got, `разрез на ${cut}`).toEqual([
        { event: "state", data: '{"state":"planning"}', id: "1" },
        { event: "plan", data: '{"plan":[]}', id: "2" },
      ]);
    }
  });

  it("многострочные data, комментарии и событие без имени", () => {
    const p = new SseParser();
    expect(p.push(": ping\n\ndata: a\ndata: b\n\n")).toEqual([{ event: "message", data: "a\nb" }]);
  });

  it("кириллица, разрезанная посреди байтов, не портится", async () => {
    const bytes = new TextEncoder().encode(formatSse([{ event: "answer", data: '{"summary":"Остаток 3 870,40 BYN"}', id: "9" }]));
    const mid = 30;
    const got: SseEvent[] = [];
    const res = await readSse(streamOf([bytes.slice(0, mid), bytes.slice(mid)]), (e) => got.push(e));
    expect(res).toEqual({ closed: true, lastId: "9" });
    expect(JSON.parse(got[0].data).summary).toBe("Остаток 3 870,40 BYN");
  });

  it("незавершённое событие при закрытии потока не считается полученным", async () => {
    const got: SseEvent[] = [];
    const res = await readSse(streamOf(["event: state\ndata: {}\n\nevent: answer\ndata: {\"kind\""]), (e) => got.push(e));
    expect(res.closed).toBe(true);
    expect(got.map((e) => e.event)).toEqual(["state"]);
  });

  it("обрыв сети посреди потока — исключение, полученные до него события остаются", async () => {
    const got: SseEvent[] = [];
    await expect(readSse(streamOf(["event: state\ndata: {}\n\n"], true), (e) => got.push(e))).rejects.toThrow("network error");
    expect(got).toHaveLength(1);
  });
});
