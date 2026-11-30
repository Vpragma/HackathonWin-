import { useState } from "react";
import { saveBlob } from "../api/money";
import { config } from "../config";
import type { Document } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { formatDate } from "../format/date";
import { formatMoney } from "../format/money";
import { useSession } from "../session/SessionProvider";
import { hasText, t } from "../texts";

type Row = [label: string, value: string, main?: boolean];
const CERTIFICATES = new Set(["certificate_balance", "certificate_account"]);

const str = (v: unknown): string => (v === null || v === undefined ? "" : String(v));

/**
 * Строки карточки для документов «Деньги под контролем» (docs/10): досрочное погашение, заявка на карту,
 * смена пакета услуг, справка. Числа — из самого документа: их посчитал и записал банк, и они входят
 * в отпечаток, который человек подписывает.
 */
export function detailRows(doc: Document): Row[] {
  const d = (doc.details ?? {}) as Record<string, unknown>;
  const money = (name: string) => formatMoney(str(d[name]), doc.currency ?? "BYN");
  const rows: Row[] = [];
  if (doc.type === "loan_repayment") {
    const mode = str(d.mode);
    if (d.contract) rows.push([t("sign.details.loan_contract"), t("sign.details.loan_contract_value", { contract: str(d.contract) }), true]);
    const modeKey = `sign.details.loan_modes.${mode}`;
    if (hasText(modeKey)) rows.push([t("sign.details.loan_mode"), t(modeKey)]);
    if (mode === "reduce_payment" && d.payment_after) rows.push([t("sign.details.loan_payment"), t("sign.details.instead", { after: money("payment_after"), before: money("payment_before") })]);
    if (mode === "reduce_term" && d.last_due_after) rows.push([t("sign.details.loan_last_due"), t("sign.details.instead", { after: formatDate(str(d.last_due_after)), before: formatDate(str(d.last_due_before)) })]);
    if (d.saved) rows.push([t("sign.details.loan_saved"), money("saved")]);
    if (d.balance_after) rows.push([t("sign.details.loan_balance_after"), money("balance_after")]);
    if (mode === "full" && d.balance) {
      rows.push([t("sign.details.loan_balance"), money("balance")]);
      rows.push([t("sign.details.loan_interest"), money("interest")]);
    }
  } else if (doc.type === "request") {
    const kind = str(d.kind);
    if (kind === "card_order" && d.title) rows.push([t("sign.details.card"), str(d.title), true]);
    if (kind === "tariff_change" && d.title) {
      rows.push([t("sign.details.plan"), str(d.title), true]);
      if (d.monthly_fee) rows.push([t("sign.details.plan_fee"), t("sign.details.per_month", { amount: money("monthly_fee") })]);
    }
    if (kind === "overdraft_change" && d.new_limit) {
      // новый лимит овердрафта: сколько станет и сколько было — из документа банка, это и подписывают
      rows.push([t("bankb.overdraft.new_limit"), d.old_limit ? t("sign.details.instead", { after: money("new_limit"), before: money("old_limit") }) : money("new_limit"), true]);
      if (d.rate_percent) rows.push([t("bankb.overdraft.rate"), t("bankb.overdraft.rate_value", { rate: str(d.rate_percent).replace(".", ",") })]);
    }
    if (CERTIFICATES.has(kind)) {
      const kindKey = `sign.details.certificates.${kind}`;
      rows.push([t("sign.details.certificate"), hasText(kindKey) ? t(kindKey) : kind, true]);
      rows.push([t("sign.details.certificate_language"), t(d.language === "en" ? "sign.details.languages.en" : "sign.details.languages.ru")]);
      if (d.as_of) rows.push([t("sign.details.certificate_as_of"), formatDate(str(d.as_of))]);
    }
  } else if (doc.type === "assistant_rule") {
    // своё правило для помощника: что за правило — из документа банка
    if (d.action === "delete") rows.push([t("sign.details.rule"), t("sign.details.rule_delete"), true]);
    else if (d.title) rows.push([t("sign.details.rule"), str(d.title), true]);
  } else if (doc.type === "assistant_reminder") {
    // напоминание: о чём и когда — из документа банка, а не из текста помощника
    if (d.text) rows.push([t("sign.details.reminder_text"), str(d.text), true]);
    if (d.remind_on) rows.push([t("sign.details.reminder_date"), formatDate(str(d.remind_on))]);
    else if (d.days_before !== undefined && d.days_before !== null) rows.push([t("sign.details.reminder_date"), t("sign.details.reminder_days_before", { days: str(d.days_before) })]);
  }
  return rows;
}

export function DocDetailRows({ doc }: { doc: Document }) {
  return (
    <>
      {detailRows(doc).map(([label, value, main]) => (
        <div key={label} className={main ? "fields__row fields__row--main" : "fields__row"}>
          <dt>{label}</dt>
          <dd>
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
