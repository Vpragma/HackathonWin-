import { useState } from "react";
import { Link } from "react-router";
import { useNarrow } from "../components/useNarrow";
import { t, tAgent } from "../texts";
import { Sheet } from "../v4/Sheet";
import type { AgentResponse, Fact } from "../contracts/agent_response";
import { BankText } from "../components/BankText";

/** Сколько знаков ответа телефон показывает целиком: длиннее — суть и «Подробнее». */
export const LONG = 200;
/** Сколько строк ответа-чтения видно сразу на телефоне. */
const ROWS = 4;

export type Part = NonNullable<AgentResponse["summary_parts"]>[number];

/** Кусок текста итога: строка или ссылка на факт. */
function FactButton({ fact, label, active, onFact, controls, big = false }: { fact: Fact; label: string; active: boolean; onFact: (id: string | null) => void; controls: string; big?: boolean }) {
  // главное число ответа — по общему правилу крупных сумм: код валюты вдвое мельче цифр
  const unit = big && fact.unit && label.endsWith(fact.unit) ? fact.unit : "";
  return (
    <button
      type="button"
      className="fact-link num"
      data-source={fact.source ?? "bank"}
      aria-expanded={active}
      aria-controls={controls}
      aria-label={`${fact.label}: ${label}`}
      onClick={() => onFact(active ? null : fact.id)}
    >
      {unit ? (
        <span className="big-money">
          {label.slice(0, -unit.length)}
          <span className="big-money__cur">{unit}</span>
        </span>
      ) : (
        label
      )}
    </button>
  );
}

/** Знак сразу за числом («800,00 BYN.»): число — кнопка, и без обёртки точка уезжала на новую строку. */
const AFTER_NUMBER = /^[.,;:!?…)»”]+/;
/** Строка-пункт: со знаком списка или с номером документа. */
const ITEM = /^\s*(?:[-–—•*]\s|\d+[.)]\s|№)/;
const LIST_MARK = /^\s*(?:[-–—•*]|\d+[.)])\s+/;
/** Операция и месяц выписки: «24.11.2026 — списание 800,00 BYN: …», «Ноябрь 2026 — поступлений: 2, на …». Период — не строка. */
const DATED =
  /^\s*(?:\d{2}\.\d{2}\.\d{4}|(?:январь|февраль|март|апрель|май|июнь|июль|август|сентябрь|октябрь|ноябрь|декабрь)(?:\s\d{4})?)\s[—–]\s(?!\d{2}\.\d{2}\.\d{4})/i;

/** Строка списка: пункт, документ, операция, месяц. Дата в строке — ссылка на факт, поэтому смотрим на строку целиком. */
function isRow(line: Part[]): boolean {
  return (!line[0]?.fact_id && ITEM.test(line[0]?.text ?? "")) || DATED.test(line.map((p) => p.text ?? "").join(""));
}

/**
 * Итог текстом: переносы строк — переносы, строки «- …», «• …», «1. …» — список (hq-web: список одной строкой
 * читать нельзя). Каждая цифра — ссылка на факт (summary_parts).
 */
export function SummaryText({
  answer,
  activeFact,
  onFact,
  lead = false,
  phrase = false,
  rest,
  instead,
}: {
  answer: AgentResponse;
  activeFact: string | null;
  onFact: (id: string | null) => void;
  /** Под карточкой подписи — только первая фраза: остальное карточка показывает сама (круг 2: «800» пять раз). */
  lead?: boolean;
  /** Над карточкой ответа-чтения — первая фраза словами: числа целиком показывает карточка. */
  phrase?: boolean;
  /** Продолжение списка из раскладки: на телефоне — в том же листе, что и остальной ответ, а не строками под «Подробнее». */
  rest?: string[];
  /** Первая фраза вместо слов ответа: над остановленным платежом — «Остановил», слова целиком — по «Подробнее». */
  instead?: string;
}) {
  const [all, setAll] = useState(false);
  const narrow = useNarrow();
  const facts = new Map((answer.facts ?? []).map((f) => [f.id, f]));
  const parts: Part[] = answer.summary_parts?.length ? answer.summary_parts : [{ text: answer.summary }];
  const controls = `fact-${answer.trace_id}`;

  // Куски → строки: текстовый кусок с «\n» режется на несколько строк.
  const lines: Part[][] = [[]];
  for (const p of parts) {
    if (p.fact_id) {
      lines[lines.length - 1].push(p);
      continue;
    }
    // «№» не отрывается от номера при переносе строки (круг 1: «№» в конце строки, «58» — на следующей)
    const pieces = (p.text ?? "").replace(/№ (?=\d)/g, "№ ").split(/\r?\n/);
    pieces.forEach((piece, i) => {
      if (i > 0) lines.push([]);
      if (piece) lines[lines.length - 1].push({ text: piece });
    });
  }
  // Встроенный список «текст: - а - б» (модель без переносов) — тоже список.
  if (lines.length === 1 && lines[0].length && !lines[0][0].fact_id) {
    const first = lines[0][0].text ?? "";
    if (/:\s+-\s+\S/.test(first) && (first.match(/\s-\s/g) ?? []).length >= 2) {
      const [head, ...items] = first.split(/\s+-\s+/);
      lines.splice(0, 1, [{ text: head }], ...items.map((it) => [{ text: `- ${it}` }]), ...[lines[0].slice(1)].filter((x) => x.length));
    }
  }

  const render = (line: Part[], key: number) => {
    let held = ""; // знак, который уже стоит рядом с числом перед этим куском
    return line.map((p, i) => {
      const fact = p.fact_id ? facts.get(p.fact_id) : undefined;
      if (!fact) {
        const text = held ? (p.text ?? "").slice(held.length) : p.text;
        held = "";
        return <BankText key={`${key}-${i}`} value={text} />;
      }
      const label = p.text || `${fact.value}${fact.unit ? ` ${fact.unit}` : ""}`;
      const number = <FactButton key={`${key}-${i}`} fact={fact} label={label} active={activeFact === fact.id} onFact={onFact} controls={controls} />;
      const next = line[i + 1];
      held = next && !(next.fact_id && facts.has(next.fact_id)) ? (AFTER_NUMBER.exec(next.text ?? "")?.[0] ?? "") : "";
      return held ? (
        <span key={`${key}-${i}`} className="fact-hold">
          {number}
          {held}
        </span>
      ) : (
        number
      );
    });
  };

  const whole = lines.filter((l) => l.length);
  if (phrase) {
    const said = spoken(whole);
    return said.length ? <div className="answer__summary answer__phrase">{said.map((line, i) => <p key={i}>{render(line, i)}</p>)}</div> : null;
  }
  // на телефоне длинный ответ — суть и «Подробнее» листом: до первой кнопки не больше пяти строк (запись 19:05)
  const size = whole.reduce((sum, l) => sum + l.reduce((n, p) => n + (p.text ?? "").length, 0), 0);
  const short = lead || (narrow && size > LONG);
  let shown = lead && instead ? [[{ text: instead } as Part], ...whole] : whole;
  let cut = false;
  if (lead && (narrow || !all) && shown.length) {
    const first = firstSentence(shown[0]);
    cut = first.cut || shown.length > 1;
    shown = [first.line];
  } else if (short && !all && shown.length) {
    const start = opening(shown);
    cut = start.cut;
    shown = start.lines;
  }

  const tail: Part[][] = narrow ? (rest ?? []).map((line) => [{ text: line }]) : [];
  if (tail.length) cut = true;
  const list = narrow && !lead ? firstRows([...whole, ...tail]) : null;
  if (list) {
    shown = list.lines;
    cut = list.cut;
  }

  const blocksOf = (list: Part[][]) => {
  const blocks: { list: boolean; lines: Part[][] }[] = [];
  for (const line of list) {
    const head = line[0];
    const isItem = !head.fact_id && LIST_MARK.test(head.text ?? "");
    const clean = isItem ? [{ text: (head.text ?? "").replace(LIST_MARK, "") }, ...line.slice(1)] : line;
    const prev = blocks[blocks.length - 1];
    if (prev && prev.list === isItem && isItem) prev.lines.push(clean);
    else blocks.push({ list: isItem, lines: [clean] });
  }
  return blocks;
  };

  // список не рвётся посередине: видно начало, кнопка под ним называет, сколько строк всего, и открывает список целиком
  const items = [...whole, ...tail].filter(isRow).length;
  // все строки уже на виду, спрятаны только слова под ними — «Показать все 3» звало бы к тому, что и так видно
  const hidden = items > shown.filter(isRow).length;
  const moreButton = (
    <button type="button" className="answer__more" onClick={() => setAll(true)}>
      {lead || !(tail.length || items > 1) || (items > 1 && !hidden) ? t("v4.more") : items > 1 ? t("v6.all_rows", { count: String(items) }) : t("v6.show_all")}
    </button>
  );

  const body = (list: Part[][], more: boolean, compact = true) =>
    blocksOf(list).map((b, i) =>
      b.list ? (
        <ul key={i} className="answer__list">
          {b.lines.map((l, j) => (
            <li key={j}>{render(l, i * 100 + j)}</li>
          ))}
        </ul>
      ) : (
        b.lines.map((l, j) => {
          // телефон: операция — две строки листа вместо четырёх строк слов; вслух и для пульта — те же слова сервера
          const op = compact && narrow && !lead ? operationOf(l) : null;
          return op ? (
            <p key={`${i}-${j}`} className="op7">
              <span className="visually-hidden">{render(l, i * 100 + j)}</span>
              <span className="op7__date num" aria-hidden="true">
                {op.date}
              </span>
              <b className="op7__sum num" data-in={op.income ? "true" : undefined} aria-hidden="true">
                {op.sum}
              </b>
              <span className="op7__who" aria-hidden="true">
                <BankText value={op.who} />
              </span>
            </p>
          ) : (
            <p key={`${i}-${j}`}>
              {render(l, i * 100 + j)}
              {more && lead && i === 0 && j === 0 ? <> {moreButton}</> : null}
            </p>
          );
        })
      ),
    );

  return (
    <div className="answer__summary">
      {body(shown, cut)}
      {cut && !lead ? moreButton : null}
      {narrow && all ? (
        <Sheet title={t("v4.more")} onClose={() => setAll(false)}>
          <div className="answer__summary">{body([...whole, ...tail], false, false)}</div>
        </Sheet>
      ) : null}
    </div>
  );
}

export interface OperationLine {
  date: string;
  sum: string;
  income: boolean;
  who: string;
}

const OPERATION = /^(\d{2}\.\d{2}\.\d{4}) — (списание|поступление) ([\d\s\u00a0]+,\d{2}[\s\u00a0][A-Z]{3}): (.+?)(?:, «.+»)?\.?$/u;

/** Строка операции словами сервера → дата, сумма, кто. Назначение — в «Показать все» и в выписке. Не операция — null. */
export function operationOf(line: Part[]): OperationLine | null {
  if (line.some((p) => p.fact_id)) return null;
  const m = OPERATION.exec(line.map((p) => p.text ?? "").join("").trim());
  return m ? { date: m[1], sum: `${m[2] === "поступление" ? "+" : "\u2212"}${m[3]}`, income: m[2] === "поступление", who: m[4] } : null;
}

/** Служебные слова итога: сами по себе ничего не говорят — фразой над карточкой быть не могут. */
const FILLER = new Set([tAgent("summary.answer_ready").trim()]);

/** Первая фраза ответа словами: первая строка, из неё — первое предложение. Служебная фраза пропускается. */
export function spoken(lines: Part[][]): Part[][] {
  for (const line of lines) {
    let rest = line;
    while (rest.length) {
      const { head, tail } = firstPhrase(rest);
      const text = head.map((p) => p.text ?? "").join("").trim();
      if (head.length && !FILLER.has(text) && !LIST_MARK.test(text)) return [head];
      rest = tail;
    }
  }
  return [];
}

/** Строка → первое предложение и остаток. Числа-факты не режутся, двоеточие предложения не кончает. */
function firstPhrase(line: Part[]): { head: Part[]; tail: Part[] } {
  const head: Part[] = [];
  for (let i = 0; i < line.length; i += 1) {
    const p = line[i];
    const m = p.fact_id ? null : SENTENCE_END.exec(p.text ?? "");
    if (!m) {
      head.push(p);
      continue;
    }
    const text = p.text ?? "";
    head.push({ text: text.slice(0, m.index + 1) });
    const left = text.slice(m.index + 1).trimStart();
    return { head, tail: left ? [{ text: left }, ...line.slice(i + 1)] : line.slice(i + 1) };
  }
  return { head, tail: [] };
}

const sizeOf = (line: Part[]): number => line.reduce((n, p) => n + (p.text ?? "").length, 0);

/**
 * Начало длинного ответа на телефоне: до пяти строк, остальное — по «Подробнее». Заголовок без строк под ним не остаётся: люди
 * видели «нашёл 10:» и пустоту (круг проверяющих 30.11, раздел Б).
 */
export function opening(lines: Part[][]): { lines: Part[][]; cut: boolean } {
  const out: Part[][] = [];
  let size = 0;
  for (const line of lines) {
    const n = sizeOf(line);
    const heading = out.length > 0 && /:\s*$/.test(out[out.length - 1].map((p) => p.text ?? "").join(""));
    if (out.length && !heading && (out.length >= 5 || size + n > LONG)) break;
    out.push(line);
    size += n;
  }
  // один длинный абзац — целыми фразами
  if (out.length === 1 && sizeOf(out[0]) > LONG && !out[0].some((p) => p.fact_id)) {
    const text = out[0].map((p) => p.text ?? "").join("");
    const phrases = text.match(/[^.!?]+[.!?]+(?=\s|$)|[^.!?]+$/gu) ?? [text];
    let taken = "";
    for (const phrase of phrases) {
      if (taken && (taken + phrase).length > LONG) break;
      taken += phrase;
    }
    return { lines: [[{ text: taken.trim() }]], cut: taken.trim().length < text.trim().length || lines.length > 1 };
  }
  return { lines: out, cut: out.length < lines.length };
}

/** Сколько строк списка видно на телефоне сразу. */
const FIRST_ROWS = 3;

/**
 * Список на телефоне: слова над ним и первые три строки, остальное — по «Показать все». Человек спросил, что оплатить, а на
 * первом экране не было ни одного счёта — итог и кнопка (круг 3 проверяющих, А32). Не список — null.
 */
export function firstRows(lines: Part[][]): { lines: Part[][]; cut: boolean } | null {
  const from = lines.findIndex(isRow);
  let to = from;
  while (to >= 0 && to < lines.length && to - from < FIRST_ROWS && isRow(lines[to])) to += 1;
  if (from < 0 || to - from < 2) return null;
  return { lines: lines.slice(0, to), cut: to < lines.length };
}

/** Конец фразы: точка, «!» или «?» перед пробелом и заглавной — но не точка инициала («С. М.»). */
const SENTENCE_END = /(?<![\s.(«][А-ЯЁA-Z])[.!?](?=\s+[А-ЯЁA-Z«])/;

/** Сразу после двоеточия — одно число и конец фразы. */
const COUNT = /^\s*\d{1,3}(?=\s*(?:[.!]|$))/;

/**
 * Первая фраза строки, а в ней — только сказанное до двоеточия: «Подготовил платёж: ИП Ковалёв С. М., 800,00 BYN.» →
 * «Подготовил платёж.» Кому и сколько — в карточке под фразой (круг 3: строка-пересказ над каждой карточкой).
 * Числа-факты не режутся.
 */
export function firstSentence(line: Part[]): { line: Part[]; cut: boolean } {
  const out: Part[] = [];
  for (let i = 0; i < line.length; i += 1) {
    const p = line[i];
    if (p.fact_id) {
      out.push(p);
      continue;
    }
    const text = p.text ?? "";
    const m = SENTENCE_END.exec(text);
    const colon = text.indexOf(":");
    if (colon >= 0 && (!m || colon < m.index)) {
      // «Подготовил документов: 2.» — после двоеточия одно число, оно и есть смысл фразы: без него фраза сломана
      const after = text.slice(colon + 1);
      const count = COUNT.exec(after);
      if (count) {
        out.push({ text: `${text.slice(0, colon + 1)}${count[0].trimEnd()}.` });
        return { line: out, cut: Boolean(after.slice(count[0].length).replace(/^[.!]/, "").trim()) || i < line.length - 1 };
      }
      const next = line[i + 1];
      if (!after.trim() && next && /^\d{1,3}$/.test((next.text ?? "").trim())) {
        out.push({ text }, next, { text: "." });
        return { line: out, cut: i + 2 < line.length };
      }
      out.push({ text: `${text.slice(0, colon).trimEnd()}.` });
      return { line: out, cut: true };
    }
    if (m) {
      out.push({ text: text.slice(0, m.index + 1) });
      const rest = text.slice(m.index + 1).trim() || i < line.length - 1;
      return { line: out, cut: Boolean(rest) };
    }
    out.push(p);
  }
  return { line: out, cut: false };
}

/** Сумма строкой → целые копейки (BigInt): только для ширины полосы, без parseFloat и без арифметики денег. */
function toKop(v: string): bigint {
  const m = /^-?(\d+)(?:\.(\d{1,2}))?$/.exec(v.trim());
  return m ? BigInt(m[1]) * 100n + BigInt((m[2] ?? "").padEnd(2, "0") || "0") : 0n;
}

/** Доля строки от наибольшей, шагом 5 % — для полосы в таблице. */
export function shareOf(raw: string, max: string): number {
  const a = toKop(raw);
  const b = toKop(max);
  if (b <= 0n) return 0;
  const pct = Number((a * 100n) / b);
  return Math.max(0, Math.min(100, Math.round(pct / 5) * 5));
}

/** «Операции» за период ответа: там же файлы выписки — PDF и CSV. Период не прочитался — без отбора. */
export function statementLink(period: string | null | undefined): string {
  const found = [...(period ?? "").matchAll(/(\d{2})\.(\d{2})\.(\d{4})/g)].map((m) => `${m[3]}-${m[2]}-${m[1]}`);
  return found.length === 2 && found[0] <= found[1] ? `/statement?from=${found[0]}&to=${found[1]}` : "/statement";
}

/** Ссылка только на свой адрес: «/agent/api/…», без «//чужой.домен» и без «javascript:». */
export function isOwnLink(url: string): boolean {
  return /^\/(?!\/)/.test(url);
}

/**
 * Ответ-чтение по AgentResponse.view (Р-48, work/DESIGN.md 6.29): подпись, главное число, строка периода,
 * таблица с долевой полосой и итогом. Что главное, решает код обработчика, интерфейс не угадывает.
 */
export function ReadView({ answer, activeFact, onFact }: { answer: AgentResponse; activeFact: string | null; onFact: (id: string | null) => void }) {
  const view = answer.view;
  const narrow = useNarrow();
  const [allRows, setAllRows] = useState(false);
  if (!view) return null;
  const facts = new Map((answer.facts ?? []).map((f) => [f.id, f]));
  const headline = view.headline_fact_id ? facts.get(view.headline_fact_id) : undefined;
  const rows = (view.table_fact_ids ?? [])
    .map((id) => facts.get(id))
    .filter((f): f is Fact => Boolean(f))
    // на телефоне главное число уже стоит крупно: той же строкой ниже оно не повторяется
    .filter((f) => !narrow || f.id !== headline?.id || view.table_fact_ids?.length === 1);
  const total = view.total_fact_id ? facts.get(view.total_fact_id) : undefined;
  const maxRaw = rows.reduce((m, f) => (toKop(f.raw) > toKop(m) ? f.raw : m), "0");
  // Полосы долей — только если все строки в одной валюте: иначе сравнивать нечего.
  const unit = (headline ?? rows[0])?.unit;
  const sameUnit = rows.every((f) => f.kind === "money" && f.unit === unit);
  const controls = `fact-${answer.trace_id}`;
  // «Доступно — Валютный счёт» — язык базы: на телефоне счёт назван по имени, «доступно» сказано один раз — у главного числа
  const available = tAgent("fact_labels.available_on", { account: "" });
  const short = (label: string) => (narrow && label.startsWith(available) && label.length > available.length ? label.slice(available.length) : label);
  const withUnit = (f: Fact) => `${f.value}${f.unit ? ` ${f.unit}` : ""}`;
  const assumptions = (answer.assumptions ?? []).map((a) => a.text).join(" ");

  const list = (shown: Fact[], foot: boolean) => (
    <table className="read__table">
      <tbody>
        {shown.map((f) => (
          <tr key={f.id}>
            <th scope="row">
              <BankText value={short(f.label)} />
            </th>
            <td className="amount-col">
              <FactButton fact={f} label={sameUnit ? f.value : withUnit(f)} active={activeFact === f.id} onFact={onFact} controls={controls} />
            </td>
            <td className="read__bar-cell" aria-hidden="true">
              {sameUnit ? <span className="read__bar" data-share={shareOf(f.raw, maxRaw)} /> : null}
            </td>
          </tr>
        ))}
      </tbody>
      {total && foot ? (
        <tfoot>
          <tr>
            <th scope="row">
              <BankText value={total.label} />
            </th>
            <td className="amount-col">
              <FactButton fact={total} label={total.value} active={activeFact === total.id} onFact={onFact} controls={controls} />
            </td>
            <td />
          </tr>
        </tfoot>
      ) : null}
    </table>
  );
  const few = narrow && rows.length > ROWS + 1;

  return (
    <div className="read p7" data-bare={view.headline_label || headline || view.period_text || assumptions ? undefined : "true"}>
      {view.headline_label ? (
        <p className="read__label">{short(view.headline_label) === view.headline_label ? view.headline_label : t("v6.available_on", { account: short(view.headline_label) })}</p>
      ) : null}
      {headline ? (
        <p className="read__headline">
          <FactButton fact={headline} label={withUnit(headline)} active={activeFact === headline.id} onFact={onFact} controls={controls} big />
        </p>
      ) : null}
      {view.period_text || assumptions ? (
        <p className="read__period">
          <BankText value={narrow ? (view.period_text ?? assumptions) : [view.period_text, assumptions].filter(Boolean).join(". ")} />
        </p>
      ) : null}
      {rows.length ? list(few ? rows.slice(0, ROWS) : rows, !few) : null}
      {few ? (
        <button type="button" className="read__all" onClick={() => setAllRows(true)}>
          {t("v6.all_rows", { count: String(rows.length) })}
        </button>
      ) : null}
      {few && allRows ? (
        <Sheet title={view.headline_label ?? t("v4.more")} onClose={() => setAllRows(false)}>
          <div className="read read--sheet">{list(rows, true)}</div>
        </Sheet>
      ) : null}
      {view.file_name && !view.file_url ? (
        <p className="read__file">
          <Link to={statementLink(view.period_text)}>{t("v6.file_on_statement")}</Link>
        </p>
      ) : null}
      {view.file_url && isOwnLink(view.file_url) ? (
        <p className="read__file">
          <a className="p7-strip read__save" href={view.file_url} download={view.file_name ?? undefined}>
            <span>{t("v7.feed.save")}</span> <BankText className="read__file-name" value={view.file_name ?? view.file_url} />
          </a>
        </p>
      ) : null}
    </div>
  );
}
