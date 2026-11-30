// Сборка .webm из готовых кадров VP8/VP9 без внешних программ: заголовок, дорожка, указатель для перемотки, кластеры.
// Длительность и указатель (Cues) записаны в начале файла, поэтому его можно сразу перематывать.

const SIZE = (n) => {
  const b = Buffer.alloc(8);
  b.writeBigUInt64BE(BigInt(n));
  b[0] = 0x01; // длина занимает семь байт: первый байт — признак
  return b;
};

/** Элемент EBML: номер (шестнадцатеричный), длина, содержимое. */
const el = (id, ...parts) => {
  const body = Buffer.concat(parts);
  return Buffer.concat([Buffer.from(id, "hex"), SIZE(body.length), body]);
};

const uint = (n, bytes) => {
  const b = Buffer.alloc(8);
  b.writeBigUInt64BE(BigInt(n));
  let from = 8 - (bytes ?? 8);
  if (bytes === undefined) while (from < 7 && b[from] === 0) from += 1;
  return b.subarray(from);
};

const float = (x) => {
  const b = Buffer.alloc(8);
  b.writeDoubleBE(x);
  return b;
};

const text = (s) => Buffer.from(s, "utf-8");

/**
 * chunks — кадры по порядку: `{ t, key, data }`, t — время показа в миллисекундах. Первый кадр — опорный.
 * Каждый опорный кадр начинает новый кластер: к нему можно перейти сразу.
 */
export function webm(chunks, { width, height, codec, durationMs, frameMs }) {
  const groups = [];
  for (const c of chunks) {
    if (c.key || !groups.length) groups.push([]);
    groups.at(-1).push(c);
  }
  const clusters = groups.map((group) => {
    const start = Math.round(group[0].t);
    const blocks = group.map((c) => {
      const head = Buffer.alloc(4);
      head[0] = 0x81; // дорожка 1
      head.writeInt16BE(Math.round(c.t) - start, 1);
      head[3] = c.key ? 0x80 : 0;
      return el("a3", head, c.data);
    });
    return { start, body: el("1f43b675", el("e7", uint(start)), ...blocks) };
  });
  const info = el("1549a966", el("2ad7b1", uint(1_000_000)), el("4489", float(durationMs)), el("4d80", text("hackathonwin")), el("5741", text("record-show")));
  const tracks = el(
    "1654ae6b",
    el(
      "ae",
      el("d7", uint(1)),
      el("73c5", uint(1)),
      el("9c", uint(0)),
      el("86", text(codec.startsWith("vp09") ? "V_VP9" : "V_VP8")),
      el("83", uint(1)),
      el("23e383", uint(Math.round(frameMs * 1e6))),
      el("e0", el("b0", uint(width)), el("ba", uint(height))),
    ),
  );
  // указатель: положения кластеров занимают по восемь байт, поэтому его длина известна заранее
  const cuesOf = (positions) => el("1c53bb6b", ...clusters.map((c, i) => el("bb", el("b3", uint(c.start, 4)), el("b7", el("f7", uint(1)), el("f1", uint(positions[i], 8))))));
  let at = info.length + tracks.length + cuesOf(clusters.map(() => 0)).length;
  const positions = clusters.map((c) => {
    const here = at;
    at += c.body.length;
    return here;
  });
  const head = el(
    "1a45dfa3",
    el("4286", uint(1)),
    el("42f7", uint(1)),
    el("42f2", uint(4)),
    el("42f3", uint(8)),
    el("4282", text("webm")),
    el("4287", uint(4)),
    el("4285", uint(2)),
  );
  return Buffer.concat([head, el("18538067", info, tracks, cuesOf(positions), ...clusters.map((c) => c.body))]);
}
