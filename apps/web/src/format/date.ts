// Даты приходят в ISO 8601. Дата без времени ("2026-11-20") не переводится в Date, чтобы часовой пояс
// не сдвинул её на сутки. Время показываем по Минску.

const DATE_ONLY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const TZ = "Europe/Minsk";

const dateFmt = new Intl.DateTimeFormat("ru-RU", { timeZone: TZ, day: "2-digit", month: "2-digit", year: "numeric" });
const timeFmt = new Intl.DateTimeFormat("ru-RU", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hour12: false });

/** "2026-11-20" или "2026-11-20T14:05:00+03:00" → "20.11.2026". */
export function formatDate(iso: string): string {
  const m = DATE_ONLY_RE.exec(iso);
  if (m) return `${m[3]}.${m[2]}.${m[1]}`;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return dateFmt.format(d);
}

/** "2026-11-20T14:05:00+03:00" → "14:05" по Минску. */
export function formatTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return timeFmt.format(d);
}

/** "20.11.2026, 14:05". */
export function formatDateTime(iso: string): string {
  return `${formatDate(iso)}, ${formatTime(iso)}`;
}
