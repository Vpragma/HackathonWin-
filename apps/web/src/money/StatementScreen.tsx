import { useMemo, useState, type FormEvent } from "react";
import { saveBlob } from "../api/money";
import { TxList } from "../components/TxList";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";
import { lastMonths } from "./num";
import { Loaded, monthLabel, Panel, Segmented } from "./parts";
import { useLoad } from "./useLoad";

type Direction = "all" | "credit" | "debit";

/**
 * «Выписка» (docs/10, разделы 2.1–2.2): период, отбор по слову и направлению, итоги и сводка по месяцам,
 * файл PDF или CSV с тем же отбором. Итоги считает банк — они равны сумме показанных строк.
 */
export function StatementScreen() {
  const { api, session } = useSession();
  const { overview } = useShell();
  const [months, setMonths] = useState<1 | 3 | 6 | 12>(3);
  const [draft, setDraft] = useState("");
  const [word, setWord] = useState("");
  const [direction, setDirection] = useState<Direction>("all");
  const [fileError, setFileError] = useState(false);
  const [busy, setBusy] = useState<"pdf" | "csv" | null>(null);
  const period = useMemo(() => lastMonths(months), [months]);
  const account = overview.status === "ready" ? (overview.data.accounts.find((a) => a.account.is_default) ?? overview.data.accounts[0])?.account : undefined;
  const query = useMemo(() => ({ from: period.from, to: period.to, word: word || undefined, direction: direction === "all" ? undefined : direction }), [period, word, direction]);

  const report = useLoad(async (api_, token) => (account ? api_.money.statement(token, account.id, query) : null), [account?.id, query]);

  function submit(e: FormEvent) {
    e.preventDefault();
    setWord(draft.trim());
  }

  async function download(format: "pdf" | "csv") {
    if (!account || !session) return;
    setBusy(format);
    setFileError(false);
    try {
      const blob = await api.money.statementFile(session.access_token, account.id, query, format);
      saveBlob(blob, `statement_${period.from.replaceAll("-", "")}_${period.to.replaceAll("-", "")}.${format}`);
    } catch {
      setFileError(true);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="page">
      <main className="page__main page__main--wide">
        <div className="page__head">
          <h1 className="page__title">{t("nav.statement")}</h1>
          <Segmented<1 | 3 | 6 | 12>
            value={months}
            label={t("money.period_label")}
            onChange={setMonths}
            options={[
              { value: 1, label: t("money.period.m1") },
              { value: 3, label: t("money.period.m3") },
              { value: 6, label: t("money.period.m6") },
              { value: 12, label: t("money.period.m12") },
            ]}
          />
        </div>

        <form className="card filter" onSubmit={submit} role="search" aria-label={t("money.statement.filter_label")}>
          <label className="field filter__word">
            <span className="field__label">{t("money.statement.word_label")}</span>
            <input className="input" value={draft} maxLength={80} placeholder={t("money.statement.word_placeholder")} onChange={(e) => setDraft(e.target.value)} />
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
          <button type="submit" className="button button--primary">
            {t("money.statement.apply")}
          </button>
          {word ? (
            <button
              type="button"
              className="button button--quiet"
              onClick={() => {
                setDraft("");
                setWord("");
              }}
            >
              {t("money.statement.reset")}
            </button>
          ) : null}
        </form>

        <Loaded state={report.state} reload={report.reload}>
          {(st) =>
            st === null ? null : (
              <>
                <section className="card totals" aria-label={t("money.statement.totals_label")}>
                  <p className="totals__period">
                    {t("money.statement.period", { from: formatDate(st.date_from), to: formatDate(st.date_to) })}
                    {st.filter?.word ? ` · ${t("money.statement.filter_note", { word: st.filter.word })}` : ""}
                  </p>
                  <dl className="totals__grid">
                    <div>
                      <dt>{t("money.statement.credit")}</dt>
                      <dd className="num" data-dir="in" data-testid="statement-credit">
                        {formatMoney(st.turnover_credit, st.currency)}
                      </dd>
                    </div>
                    <div>
                      <dt>{t("money.statement.debit")}</dt>
                      <dd className="num" data-testid="statement-debit">
                        {formatMoney(st.turnover_debit, st.currency)}
                      </dd>
                    </div>
                    <div>
                      <dt>{t("money.statement.count")}</dt>
                      <dd className="num" data-testid="statement-count">
                        {st.count}
                      </dd>
                    </div>
                    <div>
                      <dt>{t("money.statement.closing")}</dt>
                      <dd className="num">{formatMoney(st.closing_balance, st.currency)}</dd>
                    </div>
                  </dl>
                  <div className="totals__files">
                    <button type="button" className="button button--secondary button--sm" disabled={busy !== null} onClick={() => void download("pdf")}>
                      {t("money.statement.download_pdf")}
                    </button>
                    <button type="button" className="button button--secondary button--sm" disabled={busy !== null} onClick={() => void download("csv")}>
                      {t("money.statement.download_csv")}
                    </button>
                    {fileError ? (
                      <span className="totals__error" role="alert">
                        {t("money.file_error")}
                      </span>
                    ) : null}
                  </div>
                </section>

                {st.months && st.months.length > 1 ? (
                  <Panel id="st-months" title={t("money.statement.months_title")} sub={st.filter?.word && Number(st.turnover_credit) > 0 ? (st.months_without_credit?.length ? t("money.statement.gaps", { months: st.months_without_credit.map((m) => monthLabel(m)).join(", ") }) : t("money.statement.every_month")) : undefined}>
                    <table className="table" aria-label={t("money.statement.months_title")}>
                      <thead>
                        <tr>
                          <th scope="col">{t("money.table.month")}</th>
                          <th scope="col" className="amount-col">{t("money.statement.credit")}</th>
                          <th scope="col" className="amount-col">{t("money.statement.debit")}</th>
                          <th scope="col" className="amount-col">{t("money.table.count")}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {st.months.map((m) => (
                          <tr key={m.month}>
                            <th scope="row">{monthLabel(m.month)}</th>
                            <td className="amount-col num">{formatMoney(m.credit, st.currency)}</td>
                            <td className="amount-col num">{formatMoney(m.debit, st.currency)}</td>
                            <td className="amount-col num">{m.credit_count + m.debit_count}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </Panel>
                ) : null}

                <section className="card" aria-labelledby="statement-title">
                  <h2 id="statement-title" className="card__title">
                    {t("home.transactions_title")}
                  </h2>
                  {st.count === 0 ? <p className="empty">{t("money.statement.empty")}</p> : <TxList items={[...(st.transactions ?? [])].reverse()} reasons />}
                </section>
              </>
            )
          }
        </Loaded>
      </main>
    </div>
  );
}
