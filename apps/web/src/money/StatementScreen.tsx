import { useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { saveBlob } from "../api/money";
import { Icon } from "../components/Icon";
import { TxList } from "../components/TxList";
import { formatDate } from "../format/date";
import { shortIban } from "../format/iban";
import { formatMoney } from "../format/money";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { AssistantSays } from "../v4/AssistantSays";
import { BackToBank } from "../v4/BackToBank";
import { t } from "../texts";
import { EmptyNote } from "../v4/Art";
import { balanceByDay, MoneyNet } from "../v7/MoneyPicture";
import { amountStep, Paper, PaperHead } from "../v7/Paper";
import { kop, lastMonths } from "./num";
import { chooseAccount, FixedNote, hidden } from "./FixedNote";
import { Loaded, monthLabel, Panel, Segmented } from "./parts";
import { readPreset, type Preset } from "./preset";
import { useLoad } from "./useLoad";
import "./statement-note.css";

type Direction = "all" | "credit" | "debit";

/**
 * «Операции» (docs/10, разделы 2.1–2.2; вид — docs/12 по образцу T-Bank «Операции»): период «таблетками»,
 * поиск по слову и направление, две плитки «Списано / Поступило» с полосками, сводка по месяцам, операции
 * по дням; файл PDF или CSV с тем же отбором. Итоги считает банк — они равны сумме показанных строк.
 */
export function StatementScreen() {
  const [params] = useSearchParams();
  const preset = useMemo(() => readPreset(params), [params]);
  return <Statement key={params.toString()} preset={preset} />;
}

function Statement({ preset }: { preset: Preset | null }) {
  const { api, session } = useSession();
  const { overview, ask } = useShell();
  const [months, setMonths] = useState<1 | 3 | 6 | 12>(3);
  // отбор из ссылки ответа: держится, пока человек не выберет свой период
  const [fixed, setFixed] = useState(preset);
  const [draft, setDraft] = useState(preset?.word ?? "");
  const [word, setWord] = useState(preset?.word ?? "");
  const [direction, setDirection] = useState<Direction>(preset?.direction ?? "all");
  const [fileError, setFileError] = useState(false);
  const [busy, setBusy] = useState<"pdf" | "csv" | null>(null);
  const [saved, setSaved] = useState("");
  const period = useMemo(() => (fixed ? { from: fixed.from, to: fixed.to } : lastMonths(months)), [fixed, months]);
  const account = overview.status === "ready" ? chooseAccount(overview.data.accounts, fixed?.account)?.account : undefined;
  const query = useMemo(
    () => ({ from: period.from, to: period.to, word: word || undefined, direction: direction === "all" ? undefined : direction, amount: fixed?.amount || undefined, payee: fixed?.payee || undefined, category: fixed?.category || undefined }),
    [period, word, direction, fixed],
  );

  const report = useLoad(async (api_, token) => (account ? api_.money.statement(token, account.id, query) : null), [account?.id, query]);

  function submit(e: FormEvent) {
    e.preventDefault();
    setWord(draft.trim());
  }

  async function download(format: "pdf" | "csv") {
    if (!account || !session) return;
    setBusy(format);
    setFileError(false);
    setSaved("");
    try {
      const blob = await api.money.statementFile(session.access_token, account.id, query, format);
      const name = `statement_${period.from.replaceAll("-", "")}_${period.to.replaceAll("-", "")}.${format}`;
      saveBlob(blob, name);
      setSaved(name);
    } catch {
      setFileError(true);
    } finally {
      setBusy(null);
    }
  }

  /** «Вся выписка» снимает всё, что отбирал ответ помощника: и период, и направление, и слово (круг 2, находка 45). */
  function showAll() {
    setFixed(null);
    setDirection("all");
    setDraft("");
    setWord("");
  }

  return (
    <div className="page statement">
      <main className="page__main page__main--wide">
        <div className="page__head">
          <BackToBank />
          <h1 className="page__title">{t("nav.operations")}</h1>
          <Segmented<0 | 1 | 3 | 6 | 12>
            value={fixed ? 0 : months}
            label={t("money.period_label")}
            onChange={(next) => {
              setFixed(null);
              if (next) setMonths(next);
            }}
            options={[
              { value: 1, label: t("money.period.m1") },
              { value: 3, label: t("money.period.m3") },
              { value: 6, label: t("money.period.m6") },
              { value: 12, label: t("money.period.m12") },
            ]}
          />
        </div>

        <form className="filterbar" onSubmit={submit} role="search" aria-label={t("money.statement.filter_label")}>
          <label className="searchpill">
            <Icon name="search" size={18} />
            <span className="visually-hidden">{t("money.statement.word_label")}</span>
            <input className="searchpill__input" value={draft} maxLength={80} placeholder={t("money.statement.word_placeholder")} onChange={(e) => setDraft(e.target.value)} />
            {word ? (
              <button
                type="button"
                className="searchpill__clear"
                aria-label={t("money.statement.reset")}
                title={t("money.statement.reset")}
                onClick={() => {
                  setDraft("");
                  setWord("");
                }}
              >
                <Icon name="close" size={16} />
              </button>
            ) : null}
            <button type="submit" className="searchpill__go">
              {t("money.statement.apply")}
            </button>
          </label>
          <Segmented<Direction>
            value={direction}
            label={t("money.statement.direction_label")}
            onChange={setDirection}
            options={[
              { value: "all", label: t("money.statement.direction.all") },
              { value: "credit", label: t("money.statement.direction.credit") },
              { value: "debit", label: t("money.statement.direction.debit") },
            ]}
          />
        </form>

        {fixed ? <FixedNote preset={fixed} names={report.state.status === "ready" ? (report.state.data?.transactions ?? []) : []} direction={direction} word={word} onAll={showAll} /> : null}

        <Loaded state={report.state} reload={report.reload}>
          {(st) => {
            if (st === null) return null;
            // Длина полосок — только для рисования: суммы показываются строками банка, интерфейс их не считает.
            const debit = Math.abs(kop(st.turnover_debit));
            const credit = Math.abs(kop(st.turnover_credit));
            const top = Math.max(debit, credit, 1);
            return (
              <>
                {st.count > 0 && direction === "all" && !word ? (
                  <AssistantSays status={false}>
                    <p>
                      {t(credit >= debit ? "v6.voice.ops_in" : "v6.voice.ops_out")}{" "}
                      <button type="button" className="says__link" onClick={() => ask(t("v6.voice.ops_action"))}>
                        {t("v6.voice.ops_action")}
                      </button>
                    </p>
                  </AssistantSays>
                ) : null}
                <Paper plain className="st7">
                <PaperHead as="p" title={t("v7.bank.statement")} note={`${shortIban(st.iban)} · ${formatDate(st.date_from)} — ${formatDate(st.date_to)}`} seed={st.iban} />
                {st.count > 1 && direction === "all" && !word && !fixed?.amount && !fixed?.payee ? (
                  <MoneyNet
                    days={balanceByDay(st.closing_balance, st.transactions ?? [], st.date_from, st.date_to)}
                    items={st.transactions ?? []}
                    label={t("v7.bank.picture", { from: formatDate(st.date_from), to: formatDate(st.date_to) })}
                    left={formatDate(st.date_from)}
                    right={formatDate(st.date_to)}
                  />
                ) : null}
                <section className="flows" aria-label={t("money.statement.totals_label")}>
                  <button type="button" className="flow" aria-pressed={direction === "debit"} onClick={() => setDirection(direction === "debit" ? "all" : "debit")}>
                    <span className="flow__amount num" data-testid="statement-debit" data-step={amountStep(st.turnover_debit)} data-hidden={hidden("debit", direction) ? "true" : undefined}>
                      {hidden("debit", direction) ? t("money.statement.not_shown") : formatMoney(st.turnover_debit, st.currency)}
                    </span>
                    <span className="flow__label">{t("money.statement.debit")}</span>
                    {hidden("debit", direction) ? null : <span className="flow__bar" data-kind="debit" style={{ width: `${Math.max(4, (debit / top) * 100)}%` }} aria-hidden="true" />}
                  </button>
                  <button type="button" className="flow" aria-pressed={direction === "credit"} onClick={() => setDirection(direction === "credit" ? "all" : "credit")}>
                    <span className="flow__amount num" data-testid="statement-credit" data-step={amountStep(st.turnover_credit)} data-hidden={hidden("credit", direction) ? "true" : undefined}>
                      {hidden("credit", direction) ? t("money.statement.not_shown") : formatMoney(st.turnover_credit, st.currency)}
                    </span>
                    <span className="flow__label">{t("money.statement.credit")}</span>
                    {hidden("credit", direction) ? null : <span className="flow__bar" data-kind="credit" style={{ width: `${Math.max(4, (credit / top) * 100)}%` }} aria-hidden="true" />}
                  </button>
                </section>
                <section className="tile statement__ops" aria-labelledby="statement-title">
                  <h2 id="statement-title" className="visually-hidden">
                    {t("home.transactions_title")}
                  </h2>
                  {st.count === 0 ? <EmptyNote art="coins">{t("money.statement.empty")}</EmptyNote> : <TxList items={[...(st.transactions ?? [])].sort((a, b) => b.booked_at.localeCompare(a.booked_at))} reasons />}
                </section>
                </Paper>

                {st.months && st.months.length > 1 ? (
                  <Panel
                    id="st-months"
                    title={t("money.statement.months_title")}
                    sub={
                      st.filter?.word && Number(st.turnover_credit) > 0
                        ? st.months_without_credit?.length
                          ? t("money.statement.gaps", { months: st.months_without_credit.map((m) => monthLabel(m)).join(", ") })
                          : t("money.statement.every_month")
                        : undefined
                    }
                  >
                    <div className="table-scroll">
                      <table className="table" aria-label={t("money.statement.months_title")}>
                        <thead>
                          <tr>
                            <th scope="col">{t("money.table.month")}</th>
                            {/* валюта — в заголовке, а не в каждой ячейке: на телефоне таблица помещается в экран (7.10) */}
                            <th scope="col" className="amount-col">
                              {`${t("money.statement.credit")}, ${st.currency}`}
                            </th>
                            <th scope="col" className="amount-col">
                              {`${t("money.statement.debit")}, ${st.currency}`}
                            </th>
                            <th scope="col" className="amount-col">
                              {t("money.table.count")}
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {st.months.map((m) => (
                            <tr key={m.month}>
                              <th scope="row">{monthLabel(m.month)}</th>
                              <td className="amount-col num">{hidden("credit", direction) ? "—" : formatMoney(m.credit)}</td>
                              <td className="amount-col num">{hidden("debit", direction) ? "—" : formatMoney(m.debit)}</td>
                              <td className="amount-col num">{m.credit_count + m.debit_count}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </Panel>
                ) : null}

                <div className="flows__meta">
                  <span className="totals__period">
                    {t("money.statement.period", { from: formatDate(st.date_from), to: formatDate(st.date_to) })}
                    {st.filter?.word ? ` · ${t("money.statement.filter_note", { word: st.filter.word })}` : ""}
                  </span>
                  <span>
                    {t("money.statement.count")}:{" "}
                    <span className="num" data-testid="statement-count">
                      {st.count}
                    </span>
                  </span>
                  <span>
                    {t("money.statement.closing")}: <span className="num">{formatMoney(st.closing_balance, st.currency)}</span>
                  </span>
                  <span className="flows__files">
                    <button type="button" className="chip" disabled={busy !== null} onClick={() => void download("pdf")}>
                      <Icon name="download" size={16} />
                      {t("money.statement.download_pdf")}
                    </button>
                    <button type="button" className="chip" disabled={busy !== null} onClick={() => void download("csv")}>
                      <Icon name="download" size={16} />
                      {t("money.statement.download_csv")}
                    </button>
                  </span>
                  {fileError ? (
                    <span className="totals__error" role="alert">
                      {t("money.file_error")}
                    </span>
                  ) : null}
                  {saved ? (
                    <span className="file-saved" role="status">
                      {t("money.file_saved", { name: saved })}
                    </span>
                  ) : null}
                </div>
              </>
            );
          }}
        </Loaded>
      </main>
    </div>
  );
}
