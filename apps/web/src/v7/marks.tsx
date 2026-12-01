import { useId, useMemo, type ReactNode } from "react";
import { currentBank, type BankId } from "../bankChoice";

/** Силуэты банков: башня «Вежи» и ворота «Брамы» — контуры из assets/art и assets/banks; box — x, y, ширина, высота. */
const SIGN: Record<BankId, { d: string; box: [number, number, number, number] }> = {
  a: {
    d: "M42 54h44l6 58H74V92a10 10 0 0 0-20 0v20H36zM30 22h16v10h10V22h16v10h10V22h16v26a6 6 0 0 1-6 6H36a6 6 0 0 1-6-6zM60 66a4 4 0 0 1 8 0v8a4 4 0 0 1-8 0z",
    box: [30, 22, 68, 90],
  },
  b: {
    d: "M6.8 14.6a9.2 9.2 0 0 1 18.4 0h-4.3a4.9 4.9 0 0 0-9.8 0zM7.2 15.9h3.8v8.3H7.2zM21 15.9h3.8v8.3H21zM6 25.2h6.2v1.7H6zM19.8 25.2H26v1.7h-6.2z",
    box: [6, 5.4, 20, 21.5],
  },
};

/** Знак банка одним цветом (currentColor). */
export function BankSign({ bank = currentBank(), size = 24, className }: { bank?: BankId; size?: number; className?: string }) {
  const s = SIGN[bank];
  return (
    <svg className={className} width={(size * s.box[2]) / s.box[3]} height={size} viewBox={s.box.join(" ")} aria-hidden="true" focusable="false">
      <path d={s.d} fill="currentColor" fillRule="evenodd" />
    </svg>
  );
}

/** Волны сетки зависят от номера документа: у каждого листа своя гравюра, у одного номера — всегда одна и та же. */
function seedOf(text: string): number {
  let h = 7;
  for (const ch of text) h = (h * 31 + ch.charCodeAt(0)) % 9973;
  return h / 9973;
}

/** Защитная сетка шапки: волны из номера документа, у правого края в них проступает знак банка. Под числом её нет. */
export function Net({ seed = "", bank = currentBank() }: { seed?: string; bank?: BankId }) {
  const id = useId().replace(/:/g, "");
  const w = 620;
  const h = 80;
  const s = SIGN[bank];
  // знак целиком внутри шапки любой ширины: на самой широкой видно 68 из 80 по высоте
  const size = 60;
  const k = size / s.box[3];
  const x0 = w - s.box[2] * k - 26;
  const y0 = 10;
  const d = useMemo(() => {
    const f = seedOf(seed);
    const at = (x: number, y: number) => y + (3 + 2 * f) * Math.sin(x / (44 + 22 * f) + y / 26 + f * 9) + 1.5 * Math.sin(x / 19 - y / (18 + 10 * f));
    let out = "";
    for (let y = -8; y < h + 10; y += 5) {
      for (let x = 0; x <= w; x += 8) out += `${x ? "L" : "M"}${x} ${at(x, y).toFixed(1)}`;
    }
    return out;
  }, [seed]);
  return (
    <svg className="p7-net" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="xMaxYMid slice" aria-hidden="true" focusable="false">
      <defs>
        <clipPath id={id}>
          <path clipRule="evenodd" d={s.d} transform={`translate(${x0 - s.box[0] * k} ${y0 - s.box[1] * k}) scale(${k})`} />
        </clipPath>
      </defs>
      <path className="p7-net__thin" d={d} />
      <path className="p7-net__sign" fillRule="evenodd" d={s.d} transform={`translate(${x0 - s.box[0] * k} ${y0 - s.box[1] * k}) scale(${k})`} />
      <g clipPath={`url(#${id})`}>
        <path className="p7-net__thick" d={d} />
      </g>
    </svg>
  );
}

/** Галочка карандашом: Писарь проверил графу. `label` — что именно (читается с экрана, на компьютере стоит на полях). */
export function Tick({ label }: { label: string }) {
  return (
    <svg className="p7-tick" data-note={label} viewBox="0 0 24 20" role="img" aria-label={label}>
      <path d="M3 11c2 1.500 3.500 3.500 4.500 6.500C11 10 15 5 21.500 2" />
    </svg>
  );
}

/** Закладка «Вы»: ваша очередь. Одна на лист. Для чтения с экрана её слова говорит то место, на которое она указывает. */
export function Flag({ children = "Вы" }: { children?: ReactNode }) {
  return (
    <span className="p7-flag" aria-hidden="true">
      {children}
    </span>
  );
}

/** Росчерк человека одной линией: рисуется один раз после верного кода (draw). Ничего не подтверждает — подтверждает код банка. */
export function Stroke({ draw = false }: { draw?: boolean }) {
  return (
    <svg className="p7-stroke" data-draw={draw ? "true" : undefined} viewBox="0 0 240 90" aria-hidden="true" focusable="false">
      <path
        pathLength={1}
        d="M22 18C20 40 15 60 8 76M50 20C42 32 30 43 17 48c13 1 20 13 27 24 6-2 9-12 12-20 1 8-3 17 1 19 5 1 9-12 14-18 6-5 10-2 8 3-3 8-13 18-13 12 1-7 13-14 16-13-2 5-4 12 0 14 5 1 10-14 14-15 5 1-1 11 1 14 4 1 8-9 12-15-1 5-3 13 1 14 6 0 10-16 16-14 3 2-5 8-5 8s9 1 6 5c-4 5-12 2-9-2"
      />
      <path pathLength={1} d="M128 64c14-14 22-12 19-5-2 7-12 10-9 3 5-9 19-8 25-6 10 3 22-4 46-24C190 52 150 80 84 80c-30 0-50-4-46-8 8-7 70-2 170-14" />
    </svg>
  );
}

/** Печать банка: ровный край, срезанные углы, внутри — слово, номер, время и знак. «ПРИНЯТО · № 58 · 10:02». */
export function BankSeal({ word, number, time, bank, name, press = false }: { word: string; number: string; time?: string | null; bank?: BankId; name: string; press?: boolean }) {
  return (
    <span className="p7-seal" data-press={press ? "true" : undefined}>
      <BankSign bank={bank} size={34} />
      <span className="p7-seal__text">
        <b>{word}</b>
        <span className="num">{[`№ ${number}`, time].filter(Boolean).join(" · ")}</span>
        <span>{name}</span>
      </span>
    </span>
  );
}

/** Штамп антимошенника: «ОСТАНОВЛЕНО» и строкой «10:06 · Писарь». */
export function StopStamp({ word, line }: { word: string; line: string }) {
  return (
    <span className="p7-stop">
      <b>{word}</b>
      <span className="num">{line}</span>
    </span>
  );
}
