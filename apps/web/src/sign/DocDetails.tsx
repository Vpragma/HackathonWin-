import { useState } from "react";
import { saveBlob } from "../api/money";
import { config } from "../config";
import type { Document } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { formatDate } from "../format/date";
import { shortIban } from "../format/iban";
import { formatMoney } from "../format/money";
import { useSession } from "../session/SessionProvider";
import { hasText, t } from "../texts";

/** main — крупной строкой без подписи на телефоне; key — с подписью и в короткой карточке: без неё число непонятно. */
type Row = [label: string, value: string, kind?: "main" | "key"];
const CERTIFICATES = new Set(["certificate_balance", "certificate_account", "certificate_turnover", "certificate_no_debt"]);

const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v));

/** Деньги остаются у человека: получатель — он сам, и вместо имени карточка говорит, куда поступит и на каких условиях. */
export const OWN_MOVES = new Set(["fx_order", "deposit_order", "own_transfer"]);

const percent = (v: unknown): string => t("sign.details.percent", { rate: str(v).replace(".", ",") });

/** «Курс банка»: сколько рублей за одну единицу валюты — курс из документа, его и подписывают. */
function rateText(d: Record<string, unknown>): string {
  const foreign = str(d.sell_currency) === "BYN" ? str(d.buy_currency) : str(d.sell_currency);
  return t("sign.details.fx_rate_value", { rate: str(d.rate).replace(".", ","), currency: foreign });
}

/** Счёт зачисления свой — так и сказано: имя человека рядом выглядело чужим получателем (круг 2, п. 34). */
function ownAccount(doc: Document, kind: string): string {
  const iban = doc.payee?.iban ?? "";
  return t(kind === "personal_income" ? "sign.details.own_card" : "sign.details.own_account", { account: iban ? `${iban.slice(0, 4)} ${shortIban(iban)}` : "" }).trim();
}

/**
 * Строки карточки для документов «Деньги под контролем» (docs/10): досрочное погашение, заявка на карту,
 * смена пакета услуг, справка. Числа — из самого документа: их посчитал и записал банк, и они входят
 * в отпечаток, который человек подписывает.
 */
export function detailRows(doc: Document): Row[] {
  const d = (doc.details ?? {}) as Record<string, unknown>;
  const money = (name: string) => formatMoney(str(d[name]), doc.currency ?? "BYN");
  const rows: Row[] = [];
  if (doc.type === "fx_order") {
    if (d.buy_amount) rows.push([t("sign.details.fx_get"), formatMoney(str(d.buy_amount), str(d.buy_currency) || "BYN"), "key"]);
    if (d.rate) rows.push([t("sign.details.fx_rate"), rateText(d), "key"]);
    if (doc.payee?.iban) rows.push([t("sign.details.own_to"), ownAccount(doc, ""), "key"]);
  } else if (doc.type === "deposit_order") {
    if (d.title) rows.push([t("sign.details.deposit"), str(d.title), "main"]);
    if (d.rate_percent) rows.push([t("sign.details.deposit_rate"), percent(d.rate_percent), "key"]);
    if (d.end_on) rows.push([t("sign.details.deposit_term"), t("sign.details.deposit_term_value", { date: formatDate(str(d.end_on)), days: str(d.term_days) }), "key"]);
    if (d.income) rows.push([t("sign.details.deposit_income"), money("income"), "key"]);
  } else if (doc.type === "own_transfer") {
    if (doc.payee?.iban) rows.push([t("sign.details.own_to"), ownAccount(doc, str(d.kind)), "key"]);
  } else if (doc.type === "loan_repayment") {
    const mode = str(d.mode);
    if (d.contract) rows.push([t("sign.details.loan_contract"), t("sign.details.loan_contract_value", { contract: str(d.contract) }), "main"]);
    const modeKey = `sign.details.loan_modes.${mode}`;
    if (hasText(modeKey)) rows.push([t("sign.details.loan_mode"), t(modeKey), "key"]);
    if (mode === "reduce_payment" && d.payment_after) rows.push([t("sign.details.loan_payment"), t("sign.details.instead", { after: money("payment_after"), before: money("payment_before") }), "key"]);
    if (mode === "reduce_term" && d.last_due_after) rows.push([t("sign.details.loan_last_due"), t("sign.details.instead", { after: formatDate(str(d.last_due_after)), before: formatDate(str(d.last_due_before)) }), "key"]);
    if (d.saved) rows.push([t("sign.details.loan_saved"), money("saved"), "key"]);
    if (d.balance_after) rows.push([t("sign.details.loan_balance_after"), money("balance_after")]);
    if (mode === "full" && d.balance) {
      rows.push([t("sign.details.loan_balance"), money("balance"), "key"]);
      rows.push([t("sign.details.loan_interest"), money("interest"), "key"]);
    }
  } else if (doc.type === "request") {
    const kind = str(d.kind);
    if (kind === "card_order" && d.title) {
      rows.push([t("sign.details.card"), str(d.title), "main"]);
      if (d.monthly_fee) rows.push([t("sign.details.card_fee"), t("sign.details.per_month", { amount: money("monthly_fee") }), "key"]);
    }
    if (kind === "tariff_change" && d.title) {
      rows.push([t("sign.details.plan"), str(d.title), "main"]);
      if (d.monthly_fee) rows.push([t("sign.details.plan_fee"), t("sign.details.per_month", { amount: money("monthly_fee") }), "key"]);
    }
    if (kind === "overdraft_change" && d.new_limit) {
      // новый лимит овердрафта: сколько станет и сколько было — из документа банка, это и подписывают
      rows.push([t("bankb.overdraft.new_limit"), d.old_limit ? t("sign.details.instead", { after: money("new_limit"), before: money("old_limit") }) : money("new_limit"), "main"]);
      if (d.rate_percent) rows.push([t("bankb.overdraft.rate"), t("bankb.overdraft.rate_value", { rate: str(d.rate_percent).replace(".", ",") }), "key"]);
    }
    if (CERTIFICATES.has(kind)) {
      const kindKey = `sign.details.certificates.${kind}`;
      rows.push([t("sign.details.certificate"), hasText(kindKey) ? t(kindKey) : kind, "main"]);
      // период, счёт, для чего, язык и плата — это и подписывают (круг 2, п. 33: «карточка пустая»)
      if (d.date_from && d.date_to) rows.push([t("sign.details.certificate_period"), `${formatDate(str(d.date_from))}–${formatDate(str(d.date_to))}`, "key"]);
      else if (d.as_of) rows.push([t("sign.details.certificate_as_of"), formatDate(str(d.as_of)), "key"]);
      if (d.account_iban) rows.push([t("sign.details.certificate_account"), shortIban(str(d.account_iban)), "key"]);
      if (d.comment) rows.push([t("sign.details.certificate_purpose"), str(d.comment), "key"]);
      rows.push([t("sign.details.certificate_language"), t(d.language === "en" ? "sign.details.languages.en" : "sign.details.languages.ru"), "key"]);
      if (d.fee !== undefined) rows.push([t("sign.details.certificate_fee"), /^0+(\.0+)?$/.test(str(d.fee)) ? t("sign.details.certificate_free") : money("fee"), "key"]);
    }
  } else if (doc.type === "card_action") {
    // что делаем и с какой картой: это и подписывают (круг 3, А13 — «подписываю вслепую»)
    const card = str(d.card);
    const key = `sign.details.card_actions.${str(d.action)}`;
    if (hasText(key)) rows.push([t(key), d.action === "set_limit" && d.new_limit ? t("sign.details.per_day", { amount: money("new_limit") }) : card, "main"]);
    if (card) rows.push([t("sign.details.card"), card, "key"]);
    if (d.reason) rows.push([t("sign.details.card_reason"), str(d.reason)]);
  } else if (doc.type === "assistant_rule") {
    // своё правило для помощника: что за правило — из документа банка
    if (d.action === "delete") rows.push([t("sign.details.rule"), t("sign.details.rule_delete"), "main"]);
    else if (d.title) rows.push([t("sign.details.rule"), str(d.title), "main"]);
  } else if (doc.type === "assistant_reminder") {
    // напоминание: о чём и когда — из документа банка, а не из текста помощника
    if (d.text) rows.push([t("sign.details.reminder_text"), str(d.text), "main"]);
    if (d.remind_on) rows.push([t("sign.details.reminder_date"), formatDate(str(d.remind_on)), "key"]);
    else if (d.days_before !== undefined && d.days_before !== null) rows.push([t("sign.details.reminder_date"), t("sign.details.reminder_days_before", { days: str(d.days_before) }), "key"]);
  }
  return rows;
}

export function DocDetailRows({ doc }: { doc: Document }) {
  return (
    <>
      {detailRows(doc).map(([label, value, kind]) => (
        <div key={label} className={kind ? `fields__row fields__row--${kind} p7-cell` : "fields__row p7-cell"}>
          <dt className="p7-label">{label}</dt>
          <dd className="p7-cell__v">
            <BankText value={value} />
          </dd>
        </div>
      ))}
    </>
  );
}

/** Исполненная заявка на справку: файл PDF у банка, скачивается по пропуску человека. */
export function CertificateDownload({ doc }: { doc: Document }) {
  const { api, session } = useSession();
  const [state, setState] = useState<"idle" | "busy" | "error">("idle");
  const d = (doc.details ?? {}) as Record<string, unknown>;
  if (doc.type !== "request" || !CERTIFICATES.has(str(d.kind)) || doc.status !== "EXECUTED" || !session) return null;

  async function download() {
    if (!session) return;
    setState("busy");
    try {
      const blob = await api.money.file(session.access_token, `${config.bankBase}/documents/${encodeURIComponent(doc.id)}/certificate`);
      saveBlob(blob, `certificate_${doc.number}_${d.language === "en" ? "en" : "ru"}.pdf`);
      setState("idle");
    } catch {
      setState("error");
    }
  }

  return (
    <p className="sign-card__file">
      <button type="button" className="button button--secondary button--sm" disabled={state === "busy"} onClick={() => void download()}>
        <Icon name="download" size={16} />
        {t("sign.details.certificate_download")}
      </button>
      {state === "error" ? (
        <span className="money-view__error" role="alert">
          {t("money.file_error")}
        </span>
      ) : null}
    </p>
  );
}

/** Платёж сообщением ISO 20022 pain.001 (docs/15, раздел 4): файл собирает банк по пропуску человека; учебная
 *  выгрузка — так и подписано рядом с кнопкой. Документ не меняется, кодов подписи в файле нет. */
const ISO_TYPES = new Set(["payment_order", "budget_payment", "own_transfer"]);

export function IsoDownload({ doc }: { doc: Document }) {
  const { api, session } = useSession();
  const [state, setState] = useState<"idle" | "busy" | "error">("idle");
  if (!ISO_TYPES.has(doc.type ?? "") || !doc.amount || !session) return null;

  async function download() {
    if (!session) return;
    setState("busy");
    try {
      const blob = await api.money.file(session.access_token, `${config.bankBase}/documents/${encodeURIComponent(doc.id)}/iso20022`);
      saveBlob(blob, `pain001-${doc.number}.xml`);
      setState("idle");
    } catch {
      setState("error");
    }
  }

  return (
    <p className="sign-card__file sign-card__iso">
      <button type="button" className="button button--text button--sm" disabled={state === "busy"} onClick={() => void download()}>
        <Icon name="download" size={16} />
        {t("sign.details.iso_download", { standard: "ISO 20022 (pain.001)" })}
      </button>
      <span className="sign-card__muted">{t("sign.details.iso_note", { standard: "ISO 20022" })}</span>
      {state === "error" ? (
        <span className="money-view__error" role="alert">
          {t("money.file_error")}
        </span>
      ) : null}
    </p>
  );
}

/** Платёжное поручение на бумаге (docs/20, часть 2, п. 5): PDF собирает банк по пропуску человека; форма учебная — так и
 *  подписано рядом с кнопкой и в самом файле. Документ не меняется. */
export function OrderPrint({ doc }: { doc: Document }) {
  const { api, session } = useSession();
  const [state, setState] = useState<"idle" | "busy" | "error">("idle");
  if (!ISO_TYPES.has(doc.type ?? "") || !doc.amount || !session) return null;

  async function download() {
    if (!session) return;
    setState("busy");
    try {
      const blob = await api.money.file(session.access_token, `${config.bankBase}/documents/${encodeURIComponent(doc.id)}/order.pdf`);
      saveBlob(blob, `payment-order-${doc.number}.pdf`);
      setState("idle");
    } catch {
      setState("error");
    }
  }

  return (
    <p className="sign-card__file sign-card__iso">
      <button type="button" className="button button--text button--sm" title={t("sign.details.order_note")} disabled={state === "busy"} onClick={() => void download()}>
        <Icon name="documents" size={16} />
        {t("sign.details.order_print")}
      </button>
      <span className="sign-card__training">{t("sign.details.order_training")}</span>
      {state === "error" ? (
        <span className="money-view__error" role="alert">
          {t("money.file_error")}
        </span>
      ) : null}
    </p>
  );
}
