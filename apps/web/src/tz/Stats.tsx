// Статистика банка из ТЗ — как «Аналитика» «Вежи» (запись человека 02.12 13:55, п. 1). Только работа, вид нарисует
// ChatGPT: траты по категориям, по месяцам с поступлениями, сравнение месяцев, «больше и меньше обычного», переход к
// операциям категории. Строки — те же, что в выписке оболочки (`operationsOf`: исполненные платежи и поступления), поэтому
// суммы сходятся с выпиской до копейки; категорию каждому документу ставит своё дополнение банка (`/ext/categories`).
// Вход — «Статистика» в «Документах» и в «Ещё»; помощник открывает её с периодом и категорией (?from=&to=&cat=).
// Быстрый вызов помощника — плитки и «Объяснить» у категории: разговор открывается с заданным вопросом.
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";

import { A, attr, bank, type Doc } from "./api";
import { operationsOf, OperationRow } from "./Home";
import { useTz } from "./TzApp";
import { isoDay, money, Page, Segmented } from "./ui";

const LABELS: Record<string, string> = {
  suppliers: "Поставщики и услуги",
  rent: "Аренда",
  taxes: "Налоги и взносы",
  telecom: "Связь и интернет",
  transport: "Транспорт и доставка",
  salary: "Зарплата",
  ads: "Реклама",
  fees: "Комиссии банка",
  other: "Прочее",
  none: "Без категории",
};
const MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"];

type Span = "month" | "prev" | "m3" | "m6";
const SPANS: [Span, string][] = [
  ["month", "Этот месяц"],
  ["prev", "Прошлый"],
  ["m3", "3 месяца"],
  ["m6", "6 месяцев"],
];

const cents = (v: string) => Math.round(Number(v || 0) * 100);
const rub = (c: number) => money((c / 100).toFixed(2));
const dot = (iso: string) => iso.split("-").reverse().join(".");
const pad = (n: number) => String(n).padStart(2, "0");
const monthKey = (iso: string) => iso.slice(0, 7);

function bounds(span: Span, now: Date): { from: string; to: string } {
  const y = now.getFullYear();
  const m = now.getMonth();
  const first = (yy: number, mm: number) => new Date(yy, mm, 1);
  const iso = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const last = (yy: number, mm: number) => new Date(yy, mm + 1, 0);
  if (span === "prev") return { from: iso(first(y, m - 1)), to: iso(last(y, m - 1)) };
  if (span === "m3") return { from: iso(first(y, m - 2)), to: iso(now) };
  if (span === "m6") return { from: iso(first(y, m - 5)), to: iso(now) };
  return { from: iso(first(y, m)), to: iso(now) };
}

function monthTitle(key: string): string {
  const [y, m] = key.split("-").map(Number);
  return `${MONTHS[m - 1]} ${y}`;
}

const dayOf = (d: Doc) => isoDay(attr(d, A.executed) || attr(d, A.date));

export function Stats() {
  const tz = useTz();
  const [params, setParams] = useSearchParams();
  const [span, setSpan] = useState<Span>("month");
  const [cats, setCats] = useState<Record<string, string> | null>(null);
  const [error, setError] = useState("");
  const preset = params.get("from") && params.get("to") ? { from: params.get("from") ?? "", to: params.get("to") ?? "" } : null;
  const [open, setOpen] = useState<string | null>(params.get("cat"));
  const picked = useRef<HTMLDivElement>(null);
  const period = preset ?? bounds(span, new Date());

  useEffect(() => {
    const stop = new AbortController();
    bank
      .categories(tz.session, stop.signal)
      .then((rows) => setCats(Object.fromEntries(rows.map((r) => [r.document_id, r.category]))))
      .catch(() => setError("Банк не отдал категории. Суммы показаны без разбивки."));
    return () => stop.abort();
  }, [tz.session]);
  useEffect(() => {
    // помощник открыл статистику с категорией: она раскрыта и на виду
    if (open && cats) picked.current?.scrollIntoView({ block: "center" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cats]);

  const all = useMemo(() => operationsOf(tz.docs, undefined, tz.incomes), [tz.docs, tz.incomes]);
  const isIn = (d: Doc) => tz.incomes.includes(d);
  const catOf = (d: Doc) => (cats ? (cats[String(d.id)] ?? "other") : "none");

  const inPeriod = all.filter((d) => dayOf(d) >= period.from && dayOf(d) <= period.to);
  const spent = inPeriod.filter((d) => !isIn(d));
  const came = inPeriod.filter(isIn);
  const total = spent.reduce((s, d) => s + cents(attr(d, A.amount)), 0);
  const income = came.reduce((s, d) => s + cents(attr(d, A.amount)), 0);

  const groups = useMemo(() => {
    const map = new Map<string, Doc[]>();
    for (const d of spent) map.set(catOf(d), [...(map.get(catOf(d)) ?? []), d]);
    return [...map.entries()]
      .map(([key, items]) => ({ key, items, sum: items.reduce((s, d) => s + cents(attr(d, A.amount)), 0) }))
      .sort((a, b) => b.sum - a.sum);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [spent.length, cats, period.from, period.to]);

  // по месяцам — последние шесть, расходы и поступления; столбец нажимается — период этого месяца
  const months = useMemo(() => {
    const now = new Date();
    const keys = Array.from({ length: 6 }, (_, i) => {
      const d = new Date(now.getFullYear(), now.getMonth() - 5 + i, 1);
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
    });
    return keys.map((key) => {
      const rows = all.filter((d) => monthKey(dayOf(d)) === key);
      return {
        key,
        out: rows.filter((d) => !isIn(d)).reduce((s, d) => s + cents(attr(d, A.amount)), 0),
        in: rows.filter(isIn).reduce((s, d) => s + cents(attr(d, A.amount)), 0),
      };
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [all]);
  const top = Math.max(1, ...months.map((m) => Math.max(m.out, m.in)));

  // сравнение месяцев и «больше и меньше обычного»: последний месяц периода против среднего трёх предыдущих
  const last = monthKey(period.to);
  const usual = useMemo(() => {
    if (!cats) return [];
    const [y, m] = last.split("-").map(Number);
    const before = [1, 2, 3].map((k) => {
      const d = new Date(y, m - 1 - k, 1);
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
    });
    const sumOf = (key: string, month: string) =>
      all.filter((d) => !isIn(d) && catOf(d) === key && monthKey(dayOf(d)) === month).reduce((s, d) => s + cents(attr(d, A.amount)), 0);
    const keys = [...new Set(all.filter((d) => !isIn(d)).map(catOf))];
    return keys
      .map((key) => ({ key, now: sumOf(key, last), usual: Math.round(before.reduce((s, mm) => s + sumOf(key, mm), 0) / 3) }))
      .filter((x) => x.now !== x.usual)
      .sort((a, b) => Math.abs(b.now - b.usual) - Math.abs(a.now - a.usual))
      .slice(0, 6);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [all, cats, last]);
  const prevKey = (() => {
    const [y, m] = last.split("-").map(Number);
    const d = new Date(y, m - 2, 1);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`;
  })();
  const lastOut = months.find((m) => m.key === last)?.out ?? all.filter((d) => !isIn(d) && monthKey(dayOf(d)) === last).reduce((s, d) => s + cents(attr(d, A.amount)), 0);
  const prevOut = all.filter((d) => !isIn(d) && monthKey(dayOf(d)) === prevKey).reduce((s, d) => s + cents(attr(d, A.amount)), 0);

  const say = (phrase: string) => tz.openChat(phrase, { path: `/tz/stats?${params.toString()}`, clientId: tz.session.clientId });
  const span_ = `с ${dot(period.from)} по ${dot(period.to)}`;

  return (
    <Page title="Статистика" subtitle={`Траты и поступления ${span_}`} back="/tz/documents">
      <div className="tz-stats" data-testid="tz-stats">
        {preset ? (
          <p className="tz-card tz-stats__preset" role="status">
            <span>Период из ответа помощника: {span_}</span>
            <button type="button" className="tz-link" onClick={() => setParams({}, { replace: true })}>
              Сбросить
            </button>
          </p>
        ) : (
          <Segmented<Span> value={span} options={SPANS} onChange={setSpan} label="Период" />
        )}

        <section className="tz-card tz-stats__sum" aria-label="Итог периода">
          <p>
            Потрачено: <strong data-testid="tz-stats-total">{rub(total)} BYN</strong>, платежей — {spent.length}
          </p>
          <p>
            Поступило: <strong>{rub(income)} BYN</strong>, поступлений — {came.length}
          </p>
        </section>

        {/* быстрый вызов помощника — как в «Веже»: нажал, и разговор открывается с вопросом */}
        <div className="tz-chips tz-stats__ask" aria-label="Спросить помощника">
          {[
            ["Траты за месяц", "Сколько я потратил в этом месяце?"],
            ["Хватит до конца месяца?", "Хватит ли денег до конца месяца?"],
            ["Где мой платёж?", "Где мой платёж?"],
            ["Как сэкономить?", "Как сэкономить?"],
          ].map(([label, phrase]) => (
            <button key={label} type="button" className="tz-chip" onClick={() => say(phrase)}>
              {label}
            </button>
          ))}
        </div>

        <section className="tz-card" aria-labelledby="tz-stats-cat">
          <h2 id="tz-stats-cat">По категориям</h2>
          {error ? <p className="tz-warn">{error}</p> : null}
          {groups.length === 0 ? <p>За этот период трат нет.</p> : null}
          {groups[0] && cats ? (
            // голос помощника над списком, как в «Веже»: на что уходит больше всего — и вопрос одной кнопкой
            <p className="tz-stats__says" data-testid="tz-stats-says">
              Больше всего уходит на «{LABELS[groups[0].key] ?? LABELS.other}»: {rub(groups[0].sum)} BYN.{" "}
              <button type="button" className="tz-link" onClick={() => say(`Почему я столько трачу на «${LABELS[groups[0].key] ?? LABELS.other}» ${span_}?`)}>
                Почему так?
              </button>
            </p>
          ) : null}
          {groups.map((g) => {
            const on = open === g.key;
            const share = total ? Math.round((g.sum / total) * 1000) / 10 : 0;
            return (
              <div key={g.key} ref={on ? picked : undefined} className={`tz-stats__cat${on ? " is-picked" : ""}`} data-cat={g.key}>
                <button type="button" className="tz-stats__row" aria-expanded={on} onClick={() => setOpen(on ? null : g.key)}>
                  <span>{LABELS[g.key] ?? LABELS.other}</span>
                  <strong>{rub(g.sum)} BYN</strong>
                  <small>
                    {String(share).replace(".", ",")} % · {g.items.length}
                  </small>
                  <span className="tz-stats__bar" style={{ width: `${Math.max(2, share)}%` }} aria-hidden="true" />
                </button>
                {on ? (
                  <div className="tz-stats__ops">
                    {g.items.map((d) => (
                      <OperationRow key={d.id} doc={d} />
                    ))}
                    <button type="button" className="tz-second" onClick={() => say(`Объясни траты на «${LABELS[g.key] ?? LABELS.other}» ${span_}`)}>
                      Объяснить
                    </button>
                  </div>
                ) : null}
              </div>
            );
          })}
        </section>

        <section className="tz-card" aria-labelledby="tz-stats-month">
          <h2 id="tz-stats-month">По месяцам</h2>
          <div className="tz-stats__months" role="list">
            {months.map((m) => (
              <button
                key={m.key}
                type="button"
                role="listitem"
                className={`tz-stats__month${monthKey(period.to) === m.key ? " is-on" : ""}`}
                aria-label={`${monthTitle(m.key)}: потрачено ${rub(m.out)} BYN, поступило ${rub(m.in)} BYN`}
                onClick={() => {
                  const [y, mm] = m.key.split("-").map(Number);
                  setParams({ from: `${m.key}-01`, to: `${m.key}-${pad(new Date(y, mm, 0).getDate())}` }, { replace: true });
                }}
              >
                <span className="tz-stats__col">
                  <i className="tz-stats__out" style={{ height: `${(m.out / top) * 100}%` }} />
                  <i className="tz-stats__in" style={{ height: `${(m.in / top) * 100}%` }} />
                </span>
                <small>{MONTHS[Number(m.key.slice(5)) - 1].slice(0, 3)}</small>
              </button>
            ))}
          </div>
        </section>

        <section className="tz-card" aria-labelledby="tz-stats-cmp">
          <h2 id="tz-stats-cmp">Сравнение месяцев</h2>
          <p>
            {monthTitle(last)}: {rub(lastOut)} BYN · {monthTitle(prevKey)}: {rub(prevOut)} BYN
            {prevOut ? ` · ${lastOut >= prevOut ? "+" : "−"}${String(Math.abs(Math.round(((lastOut - prevOut) / prevOut) * 1000) / 10)).replace(".", ",")} %` : ""}
          </p>
          <h3>Больше и меньше обычного</h3>
          {usual.length === 0 ? <p>Всё как обычно.</p> : null}
          <ul className="tz-stats__usual">
            {usual.map((x) => (
              <li key={x.key} data-dir={x.now > x.usual ? "up" : "down"}>
                {LABELS[x.key] ?? LABELS.other}: {rub(x.now)} BYN, обычно {rub(x.usual)} BYN — {x.now > x.usual ? "больше" : "меньше"} на {rub(Math.abs(x.now - x.usual))} BYN
              </li>
            ))}
          </ul>
          <button type="button" className="tz-link" onClick={() => say("Где я трачу больше обычного?")}>
            Спросить помощника
          </button>
        </section>
      </div>
    </Page>
  );
}
