import { useEffect, useState } from "react";
import { ApiError } from "../api";
import type { EarlyMode } from "../api/money";
import type { EarlyRepaymentPreview, Loan } from "../contracts/bank_money";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { useSession } from "../session/SessionProvider";
import { EmptyNote } from "../v4/Art";
import { Duo } from "../v4/Duo";
import { useShell } from "../shell/ShellContext";
import { hasText, t } from "../texts";
import { kop } from "./num";
import { Loaded, Panel } from "./parts";
import { useLoad } from "./useLoad";

const pct = (value: string) => value.replace(/\.0+$/, "").replace(".", ",");
const AMOUNT_RE = /^\d{1,7}([.,]\d{1,2})?$/;
const FIRST_AMOUNT = 2000;

/** Сумма, с которой открывается расчёт: 2 000, а если долг меньше — половина долга, но не меньше минимума по договору. */
export function firstAmount(loan: Pick<Loan, "balance" | "min_early">): string {
  const balance = kop(loan.balance);
  if (balance > FIRST_AMOUNT * 100) return String(FIRST_AMOUNT);
  return String(Math.max(Math.ceil(kop(loan.min_early) / 100), Math.floor(balance / 200)));
}

/**
 * «Кредит» (docs/10, раздел 2.9): ближайший платёж, остаток, весь график и расчёт досрочного погашения.
 * Расчёт делает банк по договору; «Подготовить» — фраза помощнику: он готовит черновик, подписывает человек.
 */
export function LoansScreen({ embedded = false }: { embedded?: boolean }) {
  const { refreshKey } = useShell();
  const loans = useLoad((api, token) => api.money.loans(token), [refreshKey]);
  const body = (
    <Loaded state={loans.state} reload={loans.reload}>
      {(items) => {
        const loan = items.find((x) => x.status === "active") ?? items[0];
        if (!loan) return <div className="card"><EmptyNote art="coins">{t("money.loans.none")}</EmptyNote></div>;
        return <LoanView loan={loan} />;
      }}
    </Loaded>
  );
  if (embedded) return body;
  return (
    <div className="page">
      <main className="page__main page__main--wide">
        <div className="page__head">
          <h1 className="page__title">{t("nav.loans")}</h1>
        </div>
        {body}
      </main>
    </div>
  );
}

function LoanView({ loan }: { loan: Loan }) {
  const next = loan.next_payment;
  const paid = (loan.schedule ?? []).filter((p) => p.paid).length;
  const total = (loan.schedule ?? []).length;
  return (
    <>
      <section className="card loan p7-scope" aria-label={loan.title}>
        <header className="loan__head">
          <span className="row__badge"><Duo name="percent" size={22} /></span>
          <div>
            <h2 className="loan__title">{loan.title}</h2>
            <p className="loan__sub">
              {t("money.loans.contract", { contract: loan.contract, rate: pct(loan.rate_percent) })}
              {loan.status === "closed" ? ` · ${t("money.loans.closed")}` : ""}
            </p>
          </div>
          <p className="loan__progress num" aria-label={t("money.loans.progress_label", { paid: String(paid), total: String(total) })}>
            {t("money.loans.progress", { paid: String(paid), total: String(total) })}
          </p>
        </header>
        <svg className="loan__bar" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true" focusable="false">
          <rect className="bars__rail" x="0" y="0" width="100" height="6" rx="3" />
          <rect className="loan__bar-fill" x="0" y="0" width={total ? (paid / total) * 100 : 0} height="6" rx="3" />
        </svg>
        <dl className="loan__grid">
          <div>
            <dt>{t("money.loans.next")}</dt>
            <dd className="num">{next ? formatMoney(next.payment, "BYN") : t("money.loans.no_payments")}</dd>
            {next ? <dd className="loan__hint">{t("money.loans.next_hint", { date: formatDate(next.due), principal: formatMoney(next.principal, "BYN"), interest: formatMoney(next.interest, "BYN") })}</dd> : null}
          </div>
          <div>
            <dt>{t("money.loans.balance")}</dt>
            <dd className="num">{formatMoney(loan.balance, "BYN")}</dd>
            <dd className="loan__hint">{t("money.loans.interest_left", { amount: formatMoney(loan.interest_left, "BYN") })}</dd>
          </div>
          <div>
            <dt>{t("money.loans.total_left")}</dt>
            <dd className="num">{formatMoney(loan.total_left, "BYN")}</dd>
            {loan.last_due ? <dd className="loan__hint">{t("money.loans.last_due", { date: formatDate(loan.last_due), count: String(loan.payments_left) })}</dd> : null}
          </div>
        </dl>
      </section>

      {loan.status === "active" ? <EarlyCalc loan={loan} /> : null}

      <Panel id="loan-schedule" title={t("money.loans.schedule_title")} wide>
        <div className="table-scroll">
          <table className="table" aria-label={t("money.loans.schedule_title")}>
            <thead>
              <tr>
                <th scope="col">{t("money.loans.col_n")}</th>
                <th scope="col">{t("money.loans.col_date")}</th>
                <th scope="col" className="amount-col">{t("money.loans.col_payment")}</th>
                <th scope="col" className="amount-col">{t("money.loans.col_principal")}</th>
                <th scope="col" className="amount-col">{t("money.loans.col_interest")}</th>
                <th scope="col" className="amount-col">{t("money.loans.col_balance")}</th>
              </tr>
            </thead>
            <tbody>
              {(loan.schedule ?? []).map((p) => (
                <tr key={p.n} data-paid={p.paid ? "true" : undefined} data-next={next && p.n === next.n ? "true" : undefined}>
                  <td className="num">{p.n}</td>
                  <th scope="row">
                    {formatDate(p.due)}
                    {p.paid ? <span className="table__tag">{t("money.loans.paid")}</span> : null}
                    {next && p.n === next.n ? <span className="table__tag table__tag--next">{t("money.loans.next_tag")}</span> : null}
                  </th>
                  <td className="amount-col num">{formatMoney(p.payment)}</td>
                  <td className="amount-col num">{formatMoney(p.principal)}</td>
                  <td className="amount-col num">{formatMoney(p.interest)}</td>
                  <td className="amount-col num">{formatMoney(p.balance)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  );
}

type Previews = { status: "idle" } | { status: "loading" } | { status: "error"; reason: string } | { status: "ready"; payment: EarlyRepaymentPreview; term: EarlyRepaymentPreview };

/** Расчёт досрочного платежа: оба варианта считает банк, человек выбирает и отправляет фразу помощнику. */
function EarlyCalc({ loan }: { loan: Loan }) {
  const { api, session } = useSession();
  const { ask } = useShell();
  const [amount, setAmount] = useState(() => firstAmount(loan));
  const [state, setState] = useState<Previews>({ status: "idle" });
  const [mode, setMode] = useState<EarlyMode>("reduce_term");
  const token = session?.access_token ?? "";
  const clean = amount.trim().replace(/\s/g, "").replace(",", ".");
  const valid = AMOUNT_RE.test(clean) && Number(clean) > 0;

  useEffect(() => {
    if (!valid || !token) {
      setState({ status: "idle" });
      return;
    }
    let cancelled = false;
    setState({ status: "loading" });
    const timer = setTimeout(() => {
      Promise.all([api.money.earlyPreview(token, loan.id, clean, "reduce_payment"), api.money.earlyPreview(token, loan.id, clean, "reduce_term")]).then(
        ([payment, term]) => {
          if (!cancelled) setState({ status: "ready", payment, term });
        },
        (error: unknown) => {
          if (cancelled) return;
          const reason = error instanceof ApiError ? String(error.details.reason ?? "other") : "other";
          setState({ status: "error", reason });
        },
      );
    }, 350);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [api, token, loan.id, clean, valid]);

  const shown = formatMoney(valid ? clean : "0", "BYN").replace(/,00(?=\D)/, "");
  const errorKey = state.status === "error" ? `money.loans.calc_errors.${state.reason}` : "";
  return (
    <Panel id="loan-calc" title={t("money.loans.calc_title")} sub={t("money.loans.calc_sub")} wide>
      <div className="calc">
        <div className="field calc__amount">
          <label className="field__label" htmlFor="calc-amount">
            {t("money.loans.calc_amount")}
          </label>
          <input id="calc-amount" className="input num" inputMode="decimal" value={amount} maxLength={12} onChange={(e) => setAmount(e.target.value)} aria-describedby="calc-hint" />
          <span id="calc-hint" className="field__hint">
            {t("money.loans.calc_hint", { min: formatMoney(loan.min_early, "BYN"), balance: formatMoney(loan.balance, "BYN") })}
          </span>
        </div>

        {state.status === "error" ? (
          <p className="notice notice--warn" role="alert">
            {hasText(errorKey) ? t(errorKey, { min: formatMoney(loan.min_early, "BYN"), balance: formatMoney(loan.balance, "BYN") }) : t("money.loans.calc_errors.other")}
          </p>
        ) : null}

        {state.status === "ready" ? (
          <div className="calc__modes" role="radiogroup" aria-label={t("money.loans.calc_modes_label")}>
            {([
              ["reduce_term", state.term],
              ["reduce_payment", state.payment],
            ] as const).map(([key, pv]) => (
              <button key={key} type="button" role="radio" aria-checked={mode === key} className="calc__mode" onClick={() => setMode(key)}>
                <span className="calc__mode-title">{t(key === "reduce_term" ? "money.loans.mode_term" : "money.loans.mode_payment")}</span>
                <span className="calc__mode-main num">
                  {key === "reduce_term"
                    ? t("money.loans.preview_term", { after: formatDate(pv.last_due_after), before: formatDate(pv.last_due_before) })
                    : t("money.loans.preview_payment", { after: formatMoney(pv.payment_after, "BYN"), before: formatMoney(pv.payment_before, "BYN") })}
                </span>
                <span className="calc__mode-saved num">{t("money.loans.saved", { saved: formatMoney(pv.saved, "BYN") })}</span>
              </button>
            ))}
          </div>
        ) : null}
        {state.status === "loading" ? (
          <p className="calc__wait" role="status">
            {t("money.loans.calc_wait")}
          </p>
        ) : null}

        <div className="calc__actions">
          <button
            type="button"
            className="button button--primary"
            disabled={state.status !== "ready"}
            onClick={() => ask(t(mode === "reduce_term" ? "money.loans.phrase_term" : "money.loans.phrase_payment", { amount: shown.replace(/\sBYN$/, "") }))}
          >
            {t("money.loans.prepare")}
          </button>
          <button type="button" className="button button--quiet" onClick={() => ask(t("money.loans.phrase_full"))}>
            {t("money.loans.full")}
          </button>
          <span className="calc__note">{t("money.loans.sign_note")}</span>
        </div>
      </div>
    </Panel>
  );
}
