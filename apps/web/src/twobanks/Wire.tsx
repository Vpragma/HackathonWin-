import { useEffect, useRef } from "react";
import { t } from "../texts";
import { address, pretty, tokens } from "./json";
import type { Wire, WireExchange } from "./types";

/** Какой обмен показан: операция и который раз за ход. Выбор общий для обоих банков — видно одно и то же в двух форматах. */
export interface Pick {
  operation: string;
  nth: number;
}

export function pickOf(list: readonly WireExchange[], index: number): Pick {
  const operation = list[index]?.operation ?? "";
  return { operation, nth: list.slice(0, index).filter((x) => x.operation === operation).length };
}

/** Банк ответил и не отказал; статус 0 — ответа не было вовсе. */
const answered = (x: WireExchange): boolean => x.status > 0 && x.status < 400;

/** Что показать сразу: создание документа, а если его не было — последний обмен. */
export function defaultIndex(list: readonly WireExchange[]): number {
  for (let i = list.length - 1; i >= 0; i -= 1) if (list[i].method === "POST" && answered(list[i]) && list[i].request) return i;
  return list.length - 1;
}

export function indexOf(list: readonly WireExchange[], pick: Pick | null): number {
  if (pick) {
    let nth = 0;
    for (let i = 0; i < list.length; i += 1) {
      if (list[i].operation !== pick.operation) continue;
      if (nth === pick.nth) return i;
      nth += 1;
    }
  }
  return defaultIndex(list);
}

/** «Как помощник спросил банк»: настоящие запросы хода списком, выбранный — с телом запроса и ответом банка. */
export function WireView({ wire, pick, onPick }: { wire: Wire; pick: Pick | null; onPick: (pick: Pick) => void }) {
  const list = wire.exchanges;
  const box = useRef<HTMLOListElement>(null);
  const current = indexOf(list, pick);
  // выбранный обмен виден в списке: выбор могли сделать в другом банке. Двигается только список, не страница
  useEffect(() => {
    const row = box.current?.children[current] as HTMLElement | undefined;
    if (!box.current || !row) return;
    const top = row.offsetTop - box.current.offsetTop;
    if (top < box.current.scrollTop || top + row.offsetHeight > box.current.scrollTop + box.current.clientHeight) box.current.scrollTop = top;
  }, [current, wire]);
  if (list.length === 0) return <p className="tb-empty">{t("twobanks.wire.none")}</p>;
  const shown = list[current];
  return (
    <div className="tb-wire">
      <ol ref={box} className="tb-calls" aria-label={t("twobanks.wire.calls", { bank: wire.bank_name })}>
        {list.map((x, i) => (
          <li key={x.n}>
            <button type="button" className="tb-call" aria-pressed={i === current} onClick={() => onPick(pickOf(list, i))}>
              <span className="tb-call__method">{x.method}</span>
              <span className="tb-call__path" data-typo="off">
                {address(x.path, x.query)}
              </span>
              <span className="tb-call__status num" data-ok={answered(x) ? "true" : "false"}>
                {x.status || "—"}
              </span>
            </button>
          </li>
        ))}
      </ol>
      <div className="tb-bodies" data-two={shown.request ? "true" : undefined}>
        {shown.request ? <Body title={t("twobanks.wire.request")} value={shown.request} /> : null}
        <Body title={t("twobanks.wire.response", { ms: String(shown.ms) })} value={shown.response} note={shown.truncated ? t("twobanks.wire.truncated") : ""} />
      </div>
      {wire.dropped > 0 ? <p className="tb-note">{t("twobanks.wire.dropped", { count: String(wire.dropped) })}</p> : null}
    </div>
  );
}

function Body({ title, value, note = "" }: { title: string; value: unknown; note?: string }) {
  return (
    <section className="tb-body">
      <h4 className="tb-body__title">
        {title}
        {note ? <span className="tb-body__note"> · {note}</span> : null}
      </h4>
      <pre className="tb-json" tabIndex={0} aria-label={title}>
        {pretty(value).map((line, i) => (
          <span key={i} className="tb-json__line">
            {tokens(line).map((x, k) => (
              <span key={k} data-kind={x.kind}>
                {x.text}
              </span>
            ))}
            {"\n"}
          </span>
        ))}
      </pre>
    </section>
  );
}
