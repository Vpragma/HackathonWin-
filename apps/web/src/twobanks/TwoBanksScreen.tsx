import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { bankName, type BankId } from "../bankChoice";
import { BankText } from "../components/BankText";
import { BankMark, Icon } from "../components/Icon";
import { StatusBadge } from "../components/StatusBadge";
import { config } from "../config";
import { ownDocumentName } from "../bankb/look";
import type { AgentResponse } from "../contracts/agent_response";
import type { Document } from "../contracts/bank";
import { formatMoney } from "../format/money";
import { ThemeToggle } from "../shell/ThemeToggle";
import { hasText, t, tList } from "../texts";
import { AssistantMark } from "../v4/Brand";
import { createHttpTwoBanks, type Side, type TwoBanksClient } from "./client";
import { differences, plural, reportLine, type DifferenceGroup, type GroupKey } from "./differences";
import { createMockTwoBanks } from "./mock";
import type { BanksReport } from "./types";
import "./twobanks.css";
import { BANKS, useTwoBanks, type SideState } from "./useTwoBanks";
import { WireView, type Pick } from "./Wire";

type View = "answers" | "diff";

/**
 * «Два банка — один помощник» (docs/21, часть 2, п. 4): одна фраза уходит в оба банка; рядом два ответа и два документа,
 * под каждым — настоящий запрос и ответ в формате этого банка; таблица отличий и строка, посчитанная кодом. Подписи
 * здесь нет, пропуска живут в памяти страницы. Показ на проекторе: 1440×900 без прокрутки.
 */
export default function TwoBanksScreen({ client }: { client?: TwoBanksClient }) {
  const own = useMemo(() => client ?? (config.apiMode === "mock" ? createMockTwoBanks() : createHttpTwoBanks()), [client]);
  const { sides, state, caps, report, asked, busy, ask, open } = useTwoBanks(own);
  const phrases = tList("twobanks.phrases");
  const [text, setText] = useState(phrases[0] ?? "");
  const [view, setView] = useState<View>("answers");
  const [pick, setPick] = useState<Pick | null>(null);
  const groups = useMemo(() => differences(caps.a, caps.b, report), [caps, report]);
  const started = BANKS.some((id) => state[id].phase !== "idle");

  useEffect(() => {
    const before = document.title;
    document.title = t("twobanks.title");
    return () => {
      document.title = before;
    };
  }, []);

  function send(phrase: string) {
    setText(phrase);
    setPick(null);
    setView("answers");
    void ask(phrase);
  }

  function show(next: View) {
    setView(next);
    if (next === "diff" && !groups.length) void open();
  }

  return (
    <div className="tb" data-view={view}>
      <header className="tb-top">
        <Link to="/" className="tb-top__brand" aria-label={t("twobanks.back")}>
          <AssistantMark size={40} />
        </Link>
        <div className="tb-top__title">
          <h1>{t("twobanks.title")}</h1>
          <p>{t("twobanks.lead")}</p>
        </div>
        <div className="tb-tabs" role="tablist" aria-label={t("twobanks.title")}>
          {(["answers", "diff"] as const).map((v) => (
            <button key={v} type="button" role="tab" id={`tb-tab-${v}`} aria-controls={`tb-panel-${v}`} aria-selected={view === v} className="tb-tabs__item" onClick={() => show(v)}>
              {t(`twobanks.tabs.${v}`)}
            </button>
          ))}
        </div>
        <ThemeToggle compact />
      </header>

      {view === "answers" ? (
        <main className="tb-panel" role="tabpanel" id="tb-panel-answers" aria-labelledby="tb-tab-answers">
          <form
            className="tb-ask"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              send(text);
            }}
          >
            <label className="tb-ask__field">
              <span className="visually-hidden">{t("twobanks.ask_label")}</span>
              <input className="tb-ask__input" value={text} maxLength={300} placeholder={t("twobanks.ask_label")} onChange={(e) => setText(e.target.value)} />
            </label>
            <button type="submit" className="button button--primary tb-ask__send" disabled={busy || !text.trim()} aria-busy={busy}>
              {t("twobanks.show")}
            </button>
            <ul className="tb-phrases" aria-label={t("twobanks.phrases_label")}>
              {phrases.map((p) => (
                <li key={p}>
                  <button type="button" className="chip" disabled={busy} aria-pressed={asked === p} onClick={() => send(p)}>
                    {p}
                  </button>
                </li>
              ))}
            </ul>
          </form>
          {started ? (
            <div className="tb-sides">
              {BANKS.map((id) => (
                <SidePanel key={id} bank={id} side={sides[id]} state={state[id]} pick={pick} onPick={setPick} />
              ))}
            </div>
          ) : (
            <Intro />
          )}
        </main>
      ) : (
        <main className="tb-panel" role="tabpanel" id="tb-panel-diff" aria-labelledby="tb-tab-diff">
          <Differences groups={groups} report={report} failed={BANKS.some((id) => state[id].phase === "error")} onRetry={() => void open()} />
        </main>
      )}

      {report ? <Total report={report} /> : null}
    </div>
  );
}

/** До первой фразы: кто с кем соединён и что сейчас будет. */
function Intro() {
  return (
    <section className="tb-intro" aria-label={t("twobanks.title")}>
      <div className="tb-intro__marks" aria-hidden="true">
        <BankMark bank="a" size={96} />
        <span className="tb-intro__line" />
        <AssistantMark size={120} />
        <span className="tb-intro__line" />
        <BankMark bank="b" size={96} />
      </div>
      <div className="tb-intro__names">
        <span>{bankName("a")}</span>
        <span>{config.productName}</span>
        <span>{bankName("b")}</span>
      </div>
      <p className="tb-intro__text">{t("twobanks.intro")}</p>
    </section>
  );
}

function SidePanel({ bank, side, state, pick, onPick }: { bank: BankId; side: Side | null; state: SideState; pick: Pick | null; onPick: (p: Pick) => void }) {
  const api = state.phase === "done" ? state.wire?.api : undefined;
  return (
    <section className="tb-side" data-bank={bank} aria-label={bankName(bank)} aria-busy={state.phase === "busy"}>
      <header className="tb-side__head">
        <BankMark bank={bank} size={40} />
        <div className="tb-side__who">
          <h2>{bankName(bank)}</h2>
          <p>{side ? <BankText value={side.client} /> : t("twobanks.entering")}</p>
        </div>
        {api ? <code className="tb-side__api">{api}</code> : null}
      </header>
      {state.phase === "busy" ? (
        <div className="tb-wait" role="status">
          <p>{state.step || t("twobanks.thinking")}</p>
          <span className="skeleton skeleton--line" />
          <span className="skeleton skeleton--line skeleton--short" />
        </div>
      ) : null}
      {state.phase === "error" ? (
        <p className="tb-error" role="alert">
          {state.text}
        </p>
      ) : null}
      {state.phase === "done" ? (
        <>
          <Answer key={state.answer.trace_id} answer={state.answer} short={state.doc !== null} />
          {state.doc ? <DocumentCard doc={state.doc} bank={bank} /> : null}
          <section className="tb-how" aria-label={t("twobanks.wire.title")}>
            <h3 className="tb-how__title">
              {t("twobanks.wire.title")}
              {state.wire?.exchanges.length ? <span className="tb-how__count num">{t(`twobanks.wire.count.${plural(state.wire.exchanges.length)}`, { count: String(state.wire.exchanges.length) })}</span> : null}
            </h3>
            {state.wire ? <WireView wire={state.wire} pick={pick} onPick={onPick} /> : <p className="tb-empty">{t("twobanks.wire.none")}</p>}
          </section>
        </>
      ) : null}
    </section>
  );
}

interface Piece {
  text: string;
  fact: boolean;
}

/** Ответ строками: что помощник написал с новой строки, то и на экране с новой строки. Числа-факты — отдельно. */
export function answerLines(answer: AgentResponse): Piece[][] {
  const refused = answer.kind === "refusal" && answer.refusal ? answer.refusal.text : null;
  const parts = refused ? [{ text: refused }] : answer.summary_parts?.length ? answer.summary_parts : [{ text: answer.summary }];
  const lines: Piece[][] = [[]];
  for (const part of parts) {
    const fact = Boolean((part as { fact_id?: string | null }).fact_id);
    (part.text ?? "").split("\n").forEach((text, i) => {
      if (i > 0) lines.push([]);
      if (text) lines[lines.length - 1].push({ text, fact });
    });
  }
  // отказ банка: что случилось — и почему, числами банка
  const why = answer.kind === "error" ? answer.error?.why : null;
  if (why && !answer.summary.includes(why)) lines.push([{ text: why, fact: false }]);
  return lines.filter((x) => x.length > 0);
}

/** Ответ помощника. Рядом с документом — первая строка: остальное в нём самом и по кнопке. */
function Answer({ answer, short }: { answer: AgentResponse; short: boolean }) {
  const [all, setAll] = useState(false);
  const lines = answerLines(answer);
  const shown = short && !all ? lines.slice(0, 1) : lines;
  const options = answer.kind === "clarification" ? (answer.options ?? []) : [];
  return (
    <div className="tb-answer">
      {shown.map((line, n) => (
        <p key={n} className="tb-answer__text">
          {line.map((p, i) =>
            p.fact ? (
              <strong key={i} className="num">
                {p.text}
              </strong>
            ) : (
              <BankText key={i} value={p.text} />
            ),
          )}
          {shown.length < lines.length ? (
            <>
              {" "}
              <button type="button" className="tb-more" onClick={() => setAll(true)}>
                {t("v4.more")}
              </button>
            </>
          ) : null}
        </p>
      ))}
      {options.length ? (
        <ul className="tb-answer__options">
          {options.slice(0, 4).map((o) => (
            <li key={o.id}>
              <BankText value={o.label} />
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** Название документа в этом банке: банк называет сам — из его данных, иначе из общих текстов. */
export function documentName(doc: Document, bank: BankId): string {
  const key = `sign.doc_types.${doc.type ?? "other"}`;
  return ownDocumentName(doc, bank) ?? (hasText(key) ? t(key) : t("sign.doc_types.other"));
}

const isZero = (amount: string | null | undefined): boolean => !amount || /^0+(\.0+)?$/.test(amount);

/** Документ, который помощник подготовил в этом банке: поля — из банка по номеру. Подписи здесь нет. */
function DocumentCard({ doc, bank }: { doc: Document; bank: BankId }) {
  const title = documentName(doc, bank);
  const code = doc.fields?.purpose_code;
  return (
    <article className="tb-doc" aria-label={`${title} № ${doc.number}`}>
      <header className="tb-doc__head">
        <h3 className="tb-doc__title">
          <BankText value={title} /> <span className="num">№ {doc.number}</span>
        </h3>
        <StatusBadge status={doc.status} />
      </header>
      {doc.payee?.name ? (
        <p className="tb-doc__payee">
          <BankText value={doc.payee.name} />
        </p>
      ) : null}
      <div className="tb-doc__line">
        <p className="num">{sumLine(doc)}</p>
        {code ? (
          <p className="tb-doc__code num">
            <BankText value={t("twobanks.doc.code", { code, title: String(doc.details?.purpose_code_title ?? "") }).trim()} />
          </p>
        ) : null}
      </div>
    </article>
  );
}

/** «800,00 + комиссия 0,30 = 800,30 BYN»: все три числа — из документа банка. */
function sumLine(doc: Document): string {
  const total = formatMoney(doc.total_debit ?? doc.amount ?? "0.00", doc.currency ?? "BYN");
  if (isZero(doc.fee)) return t("twobanks.doc.free", { total });
  return t("twobanks.doc.sum", { amount: formatMoney(doc.amount ?? "0.00"), fee: formatMoney(doc.fee ?? "0.00"), total });
}

/** Сколько строк раздела видно сразу; остальные — по кнопке «Ещё». */
const FEW: Partial<Record<GroupKey, number>> = { fees: 4, documents: 4 };
/** Что слева: два столбца одной высоты помещаются в экран проектора без прокрутки. */
const LEFT: ReadonlySet<GroupKey> = new Set<GroupKey>(["format", "fees"]);

function Differences({ groups, report, failed, onRetry }: { groups: DifferenceGroup[]; report: BanksReport | null; failed: boolean; onRetry: () => void }) {
  const [open, setOpen] = useState<readonly GroupKey[]>([]);
  if (!groups.length) {
    return failed ? (
      <div className="notice notice--danger" role="alert">
        <p>{t("twobanks.errors.silent")}</p>
        <button type="button" className="button button--secondary" onClick={onRetry}>
          {t("actions.retry")}
        </button>
      </div>
    ) : (
      <p className="tb-empty" role="status">
        {t("twobanks.diff.loading")}
      </p>
    );
  }
  const table = (g: DifferenceGroup) => {
    const rows = open.includes(g.key) ? g.rows : g.rows.slice(0, FEW[g.key]);
    return (
      <section key={g.key} className="tb-group" data-group={g.key} aria-labelledby={`tb-group-${g.key}`}>
        <table className="tb-table">
          <thead>
            <tr>
              <th scope="col" id={`tb-group-${g.key}`} className="tb-table__group">
                {t(`twobanks.diff.groups.${g.key}`)}
              </th>
              {BANKS.map((id) => (
                <th key={id} scope="col">
                  <span className="tb-table__bank">
                    <BankMark bank={id} size={18} />
                    {bankName(id)}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.what}>
                <th scope="row">{r.what}</th>
                <td data-code={g.key === "format" ? "true" : undefined}>{r.a}</td>
                <td data-code={g.key === "format" ? "true" : undefined}>{r.b}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length < g.rows.length ? (
          <button type="button" className="tb-more" onClick={() => setOpen((prev) => [...prev, g.key])}>
            {t("twobanks.diff.more", { count: String(g.rows.length - rows.length) })}
          </button>
        ) : null}
      </section>
    );
  };
  return (
    <div className="tb-diff">
      <div>
        {groups.filter((g) => LEFT.has(g.key)).map(table)}
        {report?.adapter.items.length ? (
          <section className="tb-group" data-group="files" aria-labelledby="tb-group-files">
            <table className="tb-table">
              <thead>
                <tr>
                  <th scope="col" id="tb-group-files" className="tb-table__group">
                    {t("twobanks.diff.files")}
                  </th>
                  <th scope="col">{t("twobanks.diff.lines")}</th>
                </tr>
              </thead>
              <tbody>
                {report.adapter.items.map((x) => (
                  <tr key={x.path}>
                    <th scope="row" data-code="true">
                      {x.path}
                    </th>
                    <td className="num">{x.lines}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        ) : null}
      </div>
      <div>{groups.filter((g) => !LEFT.has(g.key)).map(table)}</div>
    </div>
  );
}

/** Строка итога: числа посчитал код по файлам, здесь только слова. */
function Total({ report }: { report: BanksReport }) {
  const line = reportLine(report);
  return (
    <footer className="tb-total">
      <Icon name="check" size={24} />
      <p>
        <span>{line.adapter}</span> <strong>{line.core}</strong>
      </p>
    </footer>
  );
}
