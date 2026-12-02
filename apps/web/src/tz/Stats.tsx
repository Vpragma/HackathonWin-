import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";

import { A, attr, bank, type Doc } from "./api";
import { cents, fromCents, operationsOf, OperationRow } from "./Home";
import { useTz } from "./TzApp";
import { iban, Icon, isoDay, money, Page, Segmented, Sheet } from "./ui";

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

type Span = "week" | "year" | "month" | "prev" | "m3" | "m6";
const SPANS: [Span, string][] = [
  ["month", "Этот месяц"],
  ["prev", "Прошлый"],
  ["m3", "3 месяца"],
  ["m6", "6 месяцев"],
];

const rub = (c: number) => money(fromCents(c));
const dot = (iso: string) => iso.split("-").reverse().join(".");
const pad = (n: number) => String(n).padStart(2, "0");
const monthKey = (iso: string) => iso.slice(0, 7);

function bounds(span: Span, now: Date): { from: string; to: string } {
  const y = now.getFullYear();
  const m = now.getMonth();
  const first = (yy: number, mm: number) => new Date(yy, mm, 1);
  const iso = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const last = (yy: number, mm: number) => new Date(yy, mm + 1, 0);
  if (span === "week") return { from: iso(new Date(y, m, now.getDate() - ((now.getDay() + 6) % 7))), to: iso(now) };
  if (span === "year") return { from: iso(first(y, 0)), to: iso(now) };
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

type Group = { key: string; label: string; items: Doc[]; sum: number };
const ICONS: Record<string, string> = {
  suppliers: "briefcase",
  rent: "home",
  taxes: "statement",
  telecom: "phone",
  transport: "swap",
  salary: "person",
  fees: "coins",
};
const tone = (i: number) => `var(--tz-series-${(i % 8) + 1})`;

// Сегменты кольца и столбцы идут в том же порядке, что суммы в легенде.
function Distribution({ groups, total, bars }: { groups: Group[]; total: number; bars: boolean }) {
  // кусок под пальцем или курсором чуть выдвигается, в центре — его категория и доля (касание — то же, повторное — снять)
  const [active, setActive] = useState<number | null>(null);
  if (bars)
    return (
      <div className="tz-distribution tz-distribution--bars" aria-hidden="true">
        {groups.map((g, i) => (
          <div key={g.key}>
            <span>{g.label}</span>
            <i style={{ width: `${(100 * g.sum) / total}%`, background: tone(i) }} />
          </div>
        ))}
      </div>
    );
  const count = groups.reduce((n, g) => n + g.items.length, 0);
  const forms = { one: "операция", few: "операции" } as Record<string, string>;
  let end = 0;
  const picked = active !== null ? groups[active] : undefined;
  // название — в две строки по словам, чтобы уместилось внутри кольца
  const label = picked ? twoLines(picked.label, 14) : [];
  return (
    <svg className="tz-distribution" viewBox="0 0 250 210" aria-hidden="true" onPointerLeave={() => setActive(null)}>
      <circle cx="125" cy="105" r="77" className="tz-ring-track" />
      {groups.map((g, i) => {
        const share = total ? g.sum / total : 0;
        const start = end;
        end += share;
        if (!share) return null;
        const angle = (start + share / 2) * Math.PI * 2 - Math.PI / 2;
        const lift = active === i && share < 0.999 ? 7 : 0;
        return (
          <g
            key={g.key}
            className="tz-ring-part"
            style={{ transform: `translate(${Math.cos(angle) * lift}px, ${Math.sin(angle) * lift}px)` }}
            onPointerEnter={(e) => e.pointerType === "mouse" && setActive(i)}
            onClick={() => setActive(active === i ? null : i)}
          >
            <circle
              cx="125"
              cy="105"
              r="77"
              pathLength="100"
              fill="none"
              stroke={tone(i)}
              strokeWidth={active === i ? 40 : 36}
              // одна категория — сплошное кольцо без штриха: иначе на стыке начала и конца видна тонкая линия
              strokeDasharray={share >= 0.999 ? undefined : `${Math.max(0.01, share * 100 - (groups.length > 1 ? 0.26 : 0))} 100`}
              strokeDashoffset={share >= 0.999 ? undefined : -100 * start}
              transform="rotate(-90 125 105)"
            />
            {share >= 0.065 && (
              <text
                x={125 + Math.cos(angle) * 77}
                y={105 + Math.sin(angle) * 77}
                textAnchor="middle"
                dominantBaseline="central"
                className={"tz-ring-label tz-ring-label--" + ((i % 8) + 1)}
              >
                {Math.round(share * 100)}%
              </text>
            )}
          </g>
        );
      })}
      {picked ? (
        <>
          {label.map((line, n) => (
            <text key={n} className="tz-ring-caption tz-ring-caption--name" x="125" y={label.length > 1 ? 84 + n * 15 : 94} textAnchor="middle">
              {line}
            </text>
          ))}
          <text className="tz-ring-count" x="125" y={label.length > 1 ? 130 : 124} textAnchor="middle">
            {Math.round((100 * picked.sum) / (total || 1))}%
          </text>
        </>
      ) : (
        <>
          <text className="tz-ring-count" x="125" y="106" textAnchor="middle">
            {count}
          </text>
          <text className="tz-ring-caption" x="125" y="126" textAnchor="middle">
            {forms[new Intl.PluralRules("ru").select(count)] ?? "операций"}
          </text>
        </>
      )}
    </svg>
  );
}

export function Stats() {
  const tz = useTz();
  const [params, setParams] = useSearchParams();
  const [choice, setSpan] = useState<Span | null>(null);
  const [direction, setDirection] = useState<"out" | "in">("out");
  const [panel, setPanel] = useState<"period" | "accounts" | "search" | null>(null);
  const [account, setAccount] = useState("");
  const [query, setQuery] = useState("");
  const [bars, setBars] = useState(false);
  const all = useMemo(() => operationsOf(tz.docs, account || undefined, tz.incomes), [tz.docs, tz.incomes, account]);
  const now = new Date();
  const previous = bounds("prev", now);
  const latest = all[0] && dayOf(all[0]);
  const span = choice ?? (latest && latest >= previous.from && latest <= previous.to ? "prev" : "month");
  const [cats, setCats] = useState<Record<string, string> | null>(null);
  const [error, setError] = useState("");
  const preset = params.get("from") && params.get("to") ? { from: params.get("from") ?? "", to: params.get("to") ?? "" } : null;
  const [open, setOpen] = useState<string | null>(params.get("cat"));
  const picked = useRef<HTMLDivElement>(null);
  const period = preset ?? bounds(span, now);
  const activeSpan = preset ? (params.has("month") ? "month" : null) : span;

  useEffect(() => {
    const stop = new AbortController();
    setError("");
    setCats(null);
    bank
      .categories(tz.session, stop.signal)
      .then((rows) => setCats(Object.fromEntries(rows.map((r) => [r.document_id, r.category]))))
      .catch(() => {
        if (!stop.signal.aborted) setError("Банк не отдал категории. Суммы показаны без разбивки.");
      });
    return () => stop.abort();
  }, [tz.session]);
  useEffect(() => {
    // помощник открыл статистику с категорией: она раскрыта и на виду
    if (open && cats) picked.current?.scrollIntoView({ block: "center" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cats]);

  const isIn = (d: Doc) => tz.incomes.includes(d);
  const catOf = (d: Doc) => (cats ? (cats[String(d.id)] ?? "other") : "none");

  const inPeriod = all.filter((d) => dayOf(d) >= period.from && dayOf(d) <= period.to);
  const spent = inPeriod.filter((d) => !isIn(d));
  const came = inPeriod.filter(isIn);
  const total = spent.reduce((s, d) => s + cents(attr(d, A.amount)), 0);
  const income = came.reduce((s, d) => s + cents(attr(d, A.amount)), 0);

  const incoming = direction === "in";
  const activeRows = incoming ? came : spent;
  const amount = incoming ? income : total;
  const payer = (d: Doc) => tz.directory.find((c) => c.unp === attr(d, A.payerUnp))?.name ?? attr(d, A.payerUnp);
  const grouped = new Map<string, Group>();
  for (const d of activeRows) {
    const key = incoming ? attr(d, A.payerUnp) : catOf(d);
    const group = grouped.get(key) ?? { key, label: incoming ? payer(d) || "Плательщик" : (LABELS[key] ?? LABELS.other), items: [], sum: 0 };
    group.items.push(d);
    group.sum += cents(attr(d, A.amount));
    grouped.set(key, group);
  }
  const groups = [...grouped.values()].sort((a, b) => b.sum - a.sum);
  const selected = groups.find((g) => g.key === open);
  const searchRows = activeRows.filter((d) =>
    [payer(d), attr(d, A.payee), attr(d, A.purpose), attr(d, A.amount), attr(d, A.date)]
      .join(" ")
      .toLocaleLowerCase()
      .includes(query.trim().toLocaleLowerCase()),
  );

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
  const lastOut =
    months.find((m) => m.key === last)?.out ??
    all.filter((d) => !isIn(d) && monthKey(dayOf(d)) === last).reduce((s, d) => s + cents(attr(d, A.amount)), 0);
  const prevOut = all.filter((d) => !isIn(d) && monthKey(dayOf(d)) === prevKey).reduce((s, d) => s + cents(attr(d, A.amount)), 0);

  const say = (phrase: string) => tz.openChat(phrase, { path: `/tz/stats?${params.toString()}`, clientId: tz.session.clientId });
  const span_ = `с ${dot(period.from)} по ${dot(period.to)}`;

  const choosePeriod = (value: Span) => {
    setSpan(value);
    setParams({}, { replace: true });
    setOpen(null);
    setPanel(null);
  };
  const chooseMonth = (key: string) => {
    const [y, m] = key.split("-").map(Number);
    setParams({ from: key + "-01", to: key + "-" + pad(new Date(y, m, 0).getDate()), month: key }, { replace: true });
    setOpen(null);
    setPanel(null);
  };
  const periodLabel = preset
    ? params.has("month")
      ? monthTitle(last)
      : span_
    : span === "week"
      ? "Эта неделя"
      : span === "year"
        ? String(now.getFullYear())
        : span === "m3" || span === "m6"
          ? SPANS.find(([k]) => k === span)?.[1]
          : MONTHS[Number(last.slice(5)) - 1];
  return (
    <Page
      title="Операции"
      back="/tz/documents"
      right={
        <button className="tz-top__btn" aria-label="Поиск операций" onClick={() => setPanel("search")}>
          <Icon name="search" />
        </button>
      }
    >
      <div className="tz-stats" data-testid="tz-stats">
        <div className="tz-stats__filters">
          <button onClick={() => setPanel("period")} aria-label="Выбрать период">
            {periodLabel && periodLabel[0].toLocaleUpperCase() + periodLabel.slice(1)}
            <Icon name="down" size={14} />
          </button>
          <button onClick={() => setPanel("accounts")}>
            {account ? "…" + account.slice(-4) : "Счета и карты"}
            <Icon name="down" size={14} />
          </button>
        </div>
        {preset && !params.has("month") && (
          <p className="tz-card tz-stats__preset" role="status">
            <span>Период из ответа помощника: {span_}</span>
            <button className="tz-link" onClick={() => choosePeriod("month")}>
              Сбросить
            </button>
          </p>
        )}
        <section className="tz-stats__summary" aria-label="Итог периода">
          <Segmented
            value={direction}
            options={[
              ["out", "Расходы"],
              ["in", "Доходы"],
            ]}
            label="Вид операций"
            onChange={(v: "out" | "in") => {
              setDirection(v);
              setOpen(null);
            }}
          />
          <strong data-testid="tz-stats-total">
            {rub(amount)} <span>BYN</span>
          </strong>
          <p>{incoming ? "Доходы" : "Траты"}</p>
          <Distribution groups={groups} total={amount} bars={bars && amount > 0} />
          <div className="tz-stats__chart-tools">
            <Segmented<Span>
              value={activeSpan === "prev" ? "month" : activeSpan}
              options={[
                ["week", "Нед"],
                ["month", "Мес"],
                ["year", "Год"],
              ]}
              onChange={choosePeriod}
              label="Масштаб периода"
            />
            <button
              className="tz-round"
              onClick={() => setBars(!bars)}
              aria-label={bars ? "Кольцевая диаграмма" : "Столбчатая диаграмма"}
              aria-pressed={bars}
            >
              <Icon name={bars ? "chart" : "bars"} size={20} />
            </button>
          </div>
        </section>

        <section className="tz-stats__groups" aria-label={incoming ? "По плательщикам" : "По категориям"}>
          {error && !incoming && <p className="tz-warn">{error}</p>}
          {groups.length === 0 && <p className="tz-card">{incoming ? "За этот период поступлений нет." : "За этот период трат нет."}</p>}
          <div className="tz-stats__legend">
            {groups.map((g, i) => (
              <button
                key={g.key}
                type="button"
                className="tz-stats__row"
                data-cat={g.key}
                aria-expanded={open === g.key}
                onClick={() => setOpen(open === g.key ? null : g.key)}
              >
                <i style={{ background: tone(i) }} className={"tz-series-icon tz-ring-label--" + ((i % 8) + 1)}>
                  <Icon name={ICONS[g.key] ?? (incoming ? "person" : "coins")} size={17} />
                </i>
                <span>{g.label}</span>
                <strong>{rub(g.sum)} BYN</strong>
                <small>{amount ? Number(((100 * g.sum) / amount).toFixed(1)).toLocaleString("ru-RU") : 0} %</small>
              </button>
            ))}
          </div>
          {selected && (
            <div ref={picked} className="tz-card tz-stats__ops">
              <h2>{selected.label}</h2>
              {selected.items.map((d) => (
                <OperationRow key={d.id} doc={d} />
              ))}
              <button
                className="tz-second"
                onClick={() =>
                  say(incoming ? `Объясни поступления от ${selected.label} ${span_}` : `Объясни траты на «${selected.label}» ${span_}`)
                }
              >
                Объяснить
              </button>
            </div>
          )}
        </section>
        {activeRows.length > 0 && (
          <section className="tz-card tz-stats__recent" aria-label="Операции">
            {activeRows.slice(0, 3).map((d) => (
              <OperationRow key={d.id} doc={d} />
            ))}
            {activeRows.length > 3 && (
              <button
                className="tz-link"
                onClick={() => {
                  setQuery("");
                  setPanel("search");
                }}
              >
                Все операции · {activeRows.length}
              </button>
            )}
          </section>
        )}
        {!incoming && groups[0] && cats && (
          <p className="tz-stats__says" data-testid="tz-stats-says">
            Больше всего уходит на «{LABELS[groups[0].key] ?? LABELS.other}»: {rub(groups[0].sum)} BYN.{" "}
            <button
              type="button"
              className="tz-link"
              onClick={() => say(`Почему я столько трачу на «${LABELS[groups[0].key] ?? LABELS.other}» ${span_}?`)}
            >
              Почему так?
            </button>
          </p>
        )}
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

        <Segmented<Span> value={activeSpan} options={SPANS} onChange={choosePeriod} label="Период" />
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
                onClick={() => chooseMonth(m.key)}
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
            {prevOut
              ? ` · ${lastOut >= prevOut ? "+" : "−"}${String(Math.abs(Math.round(((lastOut - prevOut) / prevOut) * 1000) / 10)).replace(".", ",")} %`
              : ""}
          </p>
          <h3>Больше и меньше обычного</h3>
          {usual.length === 0 ? <p>Всё как обычно.</p> : null}
          <ul className="tz-stats__usual">
            {usual.map((x) => (
              <li key={x.key} data-dir={x.now > x.usual ? "up" : "down"}>
                {LABELS[x.key] ?? LABELS.other}: {rub(x.now)} BYN, обычно {rub(x.usual)} BYN — {x.now > x.usual ? "больше" : "меньше"} на{" "}
                {rub(Math.abs(x.now - x.usual))} BYN
              </li>
            ))}
          </ul>
          <button type="button" className="tz-link" onClick={() => say("Где я трачу больше обычного?")}>
            Спросить помощника
          </button>
        </section>
        {panel && (
          <Sheet
            title={panel === "accounts" ? "Счета и карты" : panel === "search" ? "Поиск операций" : "Период"}
            onClose={() => setPanel(null)}
          >
            {panel === "period" && (
              <div className="tz-stats__choices">
                <RangePick
                  from={period.from}
                  to={period.to}
                  onPick={(from, to) => {
                    setParams({ from, to }, { replace: true });
                    setOpen(null);
                    setPanel(null);
                  }}
                />
                {months
                  .slice()
                  .reverse()
                  .map((m) => (
                    <button className="tz-pick" key={m.key} onClick={() => chooseMonth(m.key)}>
                      {monthTitle(m.key)}
                    </button>
                  ))}
              </div>
            )}
            {panel === "accounts" && (
              <div className="tz-stats__choices">
                {["", ...tz.accounts.map((a) => a.number)].map((a) => (
                  <button
                    className="tz-pick"
                    key={a}
                    aria-pressed={a === account}
                    onClick={() => {
                      setAccount(a);
                      setOpen(null);
                      setPanel(null);
                    }}
                  >
                    {a ? iban(a) : "Все счета"}
                    {a === account && <Icon name="check" size={18} />}
                  </button>
                ))}
              </div>
            )}
            {panel === "search" && (
              <>
                <label className="tz-date">
                  <span>Поиск операций</span>
                  <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} />
                </label>
                {searchRows.length ? searchRows.map((d) => <OperationRow key={d.id} doc={d} />) : <p>Операции не найдены</p>}
              </>
            )}
          </Sheet>
        )}
      </div>
    </Page>
  );
}

/** Подпись в две строки по словам: не длиннее `max` знаков в строке; не влезло — многоточие во второй строке. */
function twoLines(text: string, max: number): string[] {
  const words = text.split(/\s+/u);
  const lines: string[] = [""];
  for (const w of words) {
    const cur = lines[lines.length - 1];
    if (!cur) lines[lines.length - 1] = w;
    else if ((cur + " " + w).length <= max) lines[lines.length - 1] = cur + " " + w;
    else if (lines.length < 2) lines.push(w);
    else {
      lines[1] = (lines[1] + " " + w).slice(0, max - 1) + "…";
      break;
    }
  }
  return lines.map((l) => (l.length > max ? l.slice(0, max - 1) + "…" : l));
}

/** Свой период: с дня по день, не длиннее трёх месяцев и не в будущем. */
function RangePick({ from, to, onPick }: { from: string; to: string; onPick: (from: string, to: string) => void }) {
  const [a, setA] = useState(from);
  const [b, setB] = useState(to);
  const today = new Date();
  const max = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  const limit = (() => {
    if (!a) return max;
    const d = new Date(a + "T00:00:00");
    d.setMonth(d.getMonth() + 3);
    const s = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    return s < max ? s : max;
  })();
  const problem = !a || !b ? "Выберите обе даты." : a > b ? "Начало позже конца." : b > limit ? "Не больше трёх месяцев." : "";
  return (
    <div className="tz-range">
      <div className="tz-range__row">
        <label>
          <span>С</span>
          <input type="date" value={a} max={max} onChange={(e) => setA(e.target.value)} />
        </label>
        <label>
          <span>По</span>
          <input type="date" value={b} min={a || undefined} max={limit} onChange={(e) => setB(e.target.value)} />
        </label>
      </div>
      {problem && a && b ? <small className="tz-range__bad">{problem}</small> : <small>Период — не больше трёх месяцев.</small>}
      <button type="button" className="tz-primary" disabled={Boolean(problem)} onClick={() => onPick(a, b)}>
        Показать
      </button>
    </div>
  );
}
