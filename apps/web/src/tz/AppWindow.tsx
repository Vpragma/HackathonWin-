// Кнопка «Перейти в …» под ответом (запись человека 02.12 11:45, п. 5): ответ — полностью текстом, а под ним одна
// кнопка в нужный раздел приложения с тем же отбором и подсветкой найденного. Мини-окно с уменьшенным экраном убрано.
// Нажатие плавно раскрывает раздел из места кнопки (motion.ts, 320 мс; «уменьшить движение» — сразу), в шапке раздела —
// «← К разговору», и назад — в то же место разговора.
import { useRef } from "react";
import { useNavigate } from "react-router";

import { openWindow } from "./motion";
import { Icon } from "./ui";

/** Действие интерфейса, которое несёт ответ: какой экран, с какими параметрами и что подсветить. */
export type Win =
  | { kind: "money" }
  | { kind: "docs"; ids: number[] }
  | { kind: "draft"; id: string; from?: string }
  | { kind: "statement"; account: string; from?: string; to?: string; all?: boolean }
  | { kind: "screen"; to: string };

export function routeOf(w: Win): string {
  if (w.kind === "screen") return w.to;
  if (w.kind === "money") return "/tz";
  if (w.kind === "docs") return w.ids.length === 1 ? `/tz/documents/${w.ids[0]}` : `/tz/documents?ids=${w.ids.join(",")}`;
  if (w.kind === "draft") return `/tz/create/payment?doc=${w.id}&step=4`;
  const q = new URLSearchParams();
  if (w.from) q.set("from", w.from);
  if (w.to) q.set("to", w.to);
  if (w.all) q.set("all", "1");
  return `/tz/statement/${w.account}${q.size ? `?${q}` : ""}`;
}

/** Разделы по адресу: значок и как назвать переход. */
const SCREENS: [RegExp, string, string][] = [
  [/^\/tz\/stats/, "statement", "Перейти в статистику"],
  [/^\/tz\/requisites\//, "share", "Перейти к реквизитам счёта"],
  [/^\/tz\/statement\//, "statement", "Перейти к выписке"],
  [/^\/tz\/accounts/, "gear", "Перейти к настройке счетов"],
  [/^\/tz\/profile/, "person", "Перейти в профиль организации"],
  [/^\/tz\/actions/, "book", "Перейти в журнал действий"],
  [/^\/tz\/bank-day/, "clock", "Перейти к банковскому дню"],
  [/^\/tz\/bank/, "statement", "Перейти к реквизитам банка"],
  [/^\/tz\/privacy/, "shield", "Перейти: как защищены данные"],
  [/^\/tz\/documents\?tab=rejected/, "docs", "Перейти в отказанные документы"],
  [/^\/tz\/documents\?tab=drafts/, "docs", "Перейти в черновики"],
  [/^\/tz\/documents/, "docs", "Перейти в документы"],
];

/** Значок и подпись кнопки перехода. */
export function goLabel(w: Win): [string, string] {
  if (w.kind === "screen") {
    const doc = /^\/tz\/documents\/(\d+)/.exec(w.to)?.[1];
    if (doc) return ["docs", `Открыть документ № ${doc}`];
    const hit = SCREENS.find(([rx]) => rx.test(w.to));
    return [hit?.[1] ?? "docs", hit?.[2] ?? "Перейти в раздел"];
  }
  if (w.kind === "money") return ["home", "Перейти к счетам"];
  if (w.kind === "docs") return ["docs", w.ids.length === 1 ? `Открыть платёж № ${w.ids[0]}` : `Перейти в документы · ${w.ids.length}`];
  if (w.kind === "draft") return ["plus", `Открыть платёж № ${w.id}`];
  return ["statement", "Перейти к выписке"];
}

export function GoButton({ win }: { win: Win }) {
  const navigate = useNavigate();
  const root = useRef<HTMLButtonElement>(null);
  const [icon, label] = goLabel(win);
  // раздел плавно вырастает из места кнопки; назад — сюда же (motion.ts)
  const open = () => openWindow(root.current, () => navigate(routeOf(win), { state: { fromChat: true } }));
  return (
    <button type="button" ref={root} className={`tz-go tz-go--${win.kind}`} onClick={open}>
      <Icon name={icon} size={18} />
      <span>{label}</span>
      <Icon name="chevron" size={18} />
    </button>
  );
}
