// Только для заглушки банка: банк ведёт остаток в целых копейках. Интерфейс суммы не считает никогда —
// это имитация того, что делает настоящий банк (apps/mockbank), чтобы демо на заглушке было правдоподобным.

export function toKopecks(amount: string): bigint {
  const m = /^(-)?(\d+)(?:\.(\d{1,2}))?$/.exec(amount);
  if (!m) throw new Error(`Сумма не по контракту: ${amount}`);
  const value = BigInt(m[2]) * 100n + BigInt((m[3] ?? "").padEnd(2, "0") || "0");
  return m[1] ? -value : value;
}

export function fromKopecks(value: bigint): string {
  const neg = value < 0n;
  const abs = neg ? -value : value;
  const rub = abs / 100n;
  const kop = (abs % 100n).toString().padStart(2, "0");
  return `${neg ? "-" : ""}${rub}.${kop}`;
}
