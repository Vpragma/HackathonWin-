import { bankUrl } from "../bankChoice";
import type {
  CardProduct,
  CashbackReport,
  EarlyRepaymentPreview,
  FullRepaymentQuote,
  Loan,
  MonthlyReport,
  SavingsReport,
  SpendingReport,
  StatementReport,
  TariffPlanInfo,
  TrendReport,
} from "../contracts/bank_money";
import { config } from "../config";
import { ApiError } from "./errors";
import { itemsOf, requestJson, type Page } from "./http";

export type GroupBy = "category" | "counterparty" | "month" | "season";
export type EarlyMode = "reduce_payment" | "reduce_term";

export interface StatementQuery {
  from: string;
  to: string;
  word?: string;
  direction?: "debit" | "credit";
  /** Ровно эта сумма. */
  amount?: string;
  /** Получатель или плательщик: номер записи банка. */
  payee?: string;
  /** Категория операций банка: «tax», «rent». */
  category?: string;
}

/**
 * «Деньги под контролем» (docs/10): отчёты банка для экранов «Выписка», «Аналитика», «Карты», «Кредит».
 * Считает банк; интерфейс только показывает и рисует. Записей здесь нет: любое действие — фраза помощнику,
 * который готовит черновик, а подписывает человек.
 */
export interface MoneyApi {
  statement(token: string, accountId: string, q: StatementQuery): Promise<StatementReport>;
  /** Файл выписки с тем же отбором: PDF или CSV. Скачивается по пропуску человека. */
  statementFile(token: string, accountId: string, q: StatementQuery, format: "pdf" | "csv"): Promise<Blob>;
  spending(token: string, from: string, to: string, groupBy: GroupBy): Promise<SpendingReport>;
  trends(token: string): Promise<TrendReport>;
  monthly(token: string, from: string, to: string): Promise<MonthlyReport>;
  loans(token: string): Promise<Loan[]>;
  earlyPreview(token: string, loanId: string, amount: string, mode: EarlyMode): Promise<EarlyRepaymentPreview>;
  fullQuote(token: string, loanId: string): Promise<FullRepaymentQuote>;
  cardProducts(token: string): Promise<CardProduct[]>;
  cashback(token: string, months: 3 | 6 | 12): Promise<CashbackReport>;
  savings(token: string): Promise<SavingsReport>;
  tariffPlans(token: string): Promise<TariffPlanInfo[]>;
  /** Файл по относительному адресу банка из ответа помощника (`/bank/api/v1/…`) или справка по документу. */
  file(token: string, url: string): Promise<Blob>;
}

const enc = encodeURIComponent;

function statementParams(q: StatementQuery): string {
  const parts = [`date_from=${enc(q.from)}`, `date_to=${enc(q.to)}`];
  if (q.word?.trim()) parts.push(`q=${enc(q.word.trim())}`);
  if (q.direction) parts.push(`direction=${q.direction}`);
  if (q.amount) parts.push(`amount_min=${enc(q.amount)}`, `amount_max=${enc(q.amount)}`);
  if (q.payee) parts.push(`counterparty_id=${enc(q.payee)}`);
  if (q.category) parts.push(`category=${enc(q.category)}`);
  return parts.join("&");
}

export const moneyPaths = {
  statement: (id: string, q: StatementQuery) => `/accounts/${enc(id)}/statement-report?${statementParams(q)}`,
  statementFile: (id: string, q: StatementQuery, format: string) => `/accounts/${enc(id)}/statement-file?format=${format}&${statementParams(q)}`,
  spending: (from: string, to: string, groupBy: GroupBy) => `/analytics/spending?date_from=${enc(from)}&date_to=${enc(to)}&group_by=${groupBy}`,
  trends: "/analytics/trends",
  monthly: (from: string, to: string) => `/analytics/monthly?date_from=${enc(from)}&date_to=${enc(to)}`,
  loans: "/loans",
  earlyPreview: (id: string, amount: string, mode: EarlyMode) => `/loans/${enc(id)}/early-repayment?amount=${enc(amount)}&mode=${mode}`,
  fullQuote: (id: string) => `/loans/${enc(id)}/full-repayment`,
  cardProducts: "/card-products",
  cashback: (months: number) => `/analytics/cashback?months=${months}`,
  savings: "/analytics/savings",
  tariffPlans: "/tariff-plans",
  certificate: (documentId: string) => `/documents/${enc(documentId)}/certificate`,
} as const;

/** Адрес файла из ответа помощника годится, только если это свой адрес банка: «/bank/api/v1/…». */
export function isBankFileUrl(url: string): boolean {
  return /^\/bank\/api\/v1\/[A-Za-z0-9_\-/.]+(\?[A-Za-z0-9_\-=&%.+]*)?$/.test(url);
}

async function requestBlob(url: string, token: string): Promise<Blob> {
  let res: Response;
  try {
    res = await fetch(bankUrl(url), { headers: { Authorization: `Bearer ${token}`, "X-Channel": "web" }, credentials: "same-origin" });
  } catch {
    throw new ApiError(0, null, "network");
  }
  if (!res.ok) {
    let body: unknown = null;
    try {
      body = ((await res.json()) as { error?: unknown }).error ?? null;
    } catch {
      body = null;
    }
    throw new ApiError(res.status, body as never, res.statusText);
  }
  return res.blob();
}

export function createHttpMoneyApi(base: string = config.bankBase): MoneyApi {
  return {
    statement: (token, id, q) => requestJson<StatementReport>(base, moneyPaths.statement(id, q), { token }),
    statementFile: (token, id, q, format) => requestBlob(`${base}${moneyPaths.statementFile(id, q, format)}`, token),
    spending: (token, from, to, groupBy) => requestJson<SpendingReport>(base, moneyPaths.spending(from, to, groupBy), { token }),
    trends: (token) => requestJson<TrendReport>(base, moneyPaths.trends, { token }),
    monthly: (token, from, to) => requestJson<MonthlyReport>(base, moneyPaths.monthly(from, to), { token }),
    loans: async (token) => itemsOf(await requestJson<Page<Loan>>(base, moneyPaths.loans, { token })),
    earlyPreview: (token, id, amount, mode) => requestJson<EarlyRepaymentPreview>(base, moneyPaths.earlyPreview(id, amount, mode), { token }),
    fullQuote: (token, id) => requestJson<FullRepaymentQuote>(base, moneyPaths.fullQuote(id), { token }),
    cardProducts: async (token) => itemsOf(await requestJson<Page<CardProduct>>(base, moneyPaths.cardProducts, { token })),
    cashback: (token, months) => requestJson<CashbackReport>(base, moneyPaths.cashback(months), { token }),
    savings: (token) => requestJson<SavingsReport>(base, moneyPaths.savings, { token }),
    tariffPlans: async (token) => itemsOf(await requestJson<Page<TariffPlanInfo>>(base, moneyPaths.tariffPlans, { token })),
    file: (token, url) => {
      if (!isBankFileUrl(url)) throw new ApiError(400, null, "bad_url");
      return requestBlob(url, token);
    },
  };
}

/** Отдать человеку файл, полученный по его пропуску: временная ссылка на данные в памяти и нажатие по ней. */
export function saveBlob(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

export type {
  CardProduct,
  CashbackReport,
  EarlyRepaymentPreview,
  FullRepaymentQuote,
  Loan,
  MonthlyReport,
  SavingsReport,
  SpendingReport,
  StatementReport,
  TariffPlanInfo,
  TrendReport,
};
