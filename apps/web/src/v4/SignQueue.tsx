import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { orderName } from "../bankb/docs";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { awaitingHuman } from "../components/BankRail";
import { docTitle } from "../components/docTitle";
import { Money } from "../components/Money";
import type { Document } from "../contracts/bank";
import { formatDate } from "../format/date";
import { useShell } from "../shell/ShellContext";
import { OWN_MOVES } from "../sign/DocDetails";
import { mainMoney } from "../sign/money";
import { SignAll } from "../sign/SignAll";
import { SignatureCard } from "../sign/SignatureCard";
import { t } from "../texts";
import { Art } from "./Art";
import { Duo, duoOf } from "./Duo";
import { kindIcon, payeeShort } from "./PaymentsScreen";

/**
 * «Подпись» — вкладка на телефоне и пункт колонки на компьютере (docs/17, «Продукт», п. 5): всё, что ждёт человека.
 * Список документов; выбранный — карточкой подписи с теми же полями, код вводится только в ней. Подписанный или
 * отменённый документ уходит из списка, а его карточка остаётся на экране с итогом, пока человек не пойдёт дальше.
 */
export function SignQueue() {
  const { overview, bankChanged, ask } = useShell();
  const [params, setParams] = useSearchParams();
  const [first, setFirst] = useState<string | null>(null);
  const ready = overview.status === "ready";
  const docs = ready ? awaitingHuman(overview.data.documents) : [];
  const rows = docs.filter((d) => !d.fraud_hold);
  const held = docs.filter((d) => d.fraud_hold);
  // открытый сам собой первый документ запоминаем: после подписи на его месте не должен молча оказаться другой
  const opened = params.get("doc") ?? first ?? (rows[0] ?? held[0])?.id ?? null;
  useEffect(() => {
    if (!first && opened && !params.get("doc")) setFirst(opened);
  }, [first, opened, params]);
  const current = docs.find((d) => d.id === opened) ?? null;
  const done = ready && opened !== null && !current;
  const page = useRef<HTMLDivElement>(null);
  const open = (id: string) => {
    setParams({ doc: id });
    // карточка — над списком: выбранный внизу документ виден сразу
    page.current?.closest(".app4__scroll")?.scrollTo?.({ top: 0 });
  };
  const row = (d: Document) => (
    <li key={d.id}>
      <button type="button" className="row4" aria-current={d.id === current?.id ? "true" : undefined} onClick={() => open(d.id)}>
        <span className="row4__icon" data-hold={d.fraud_hold ? "true" : undefined}>
          <Duo name={duoOf(d.fraud_hold ? "alert" : kindIcon(d))} size={22} />
        </span>
        <span className="row4__text">
          <span className="row4__title">
            <BankText value={d.payee?.name && !OWN_MOVES.has(d.type ?? "") ? payeeShort(d.payee.name) : orderName(d)} />
          </span>
          <span className="row4__sub num">
            {d.fraud_hold ? <span className="hold-mark">{t("v4.on_hold")}</span> : `${formatDate(d.created_at)} · `}
            {`№\u00a0${d.number}`}
          </span>
        </span>
        {mainMoney(d) ? (
          <span className="row4__amount">
            <Money amount={mainMoney(d)!.amount} currency={d.currency ?? undefined} />
          </span>
        ) : null}
        <Icon name="chevron-right" size={18} className="row4__go" />
      </button>
    </li>
  );

  const list =
    rows.length > 1 || (rows.length && (done || held.length)) ? (
      <ul key="rows" className="rows4 tile4" aria-label={t("v4.tabs.sign_long")}>
        {rows.map(row)}
      </ul>
    ) : null;
  const paused =
    held.length && (docs.length > 1 || done) ? (
      <section key="held" className="held4" aria-labelledby="held4-title">
        <h2 className="held4__title" id="held4-title">
          {t("v6.held_title")}
        </h2>
        <ul className="rows4 tile4" aria-label={t("v4.on_hold")}>
          {held.map(row)}
        </ul>
      </section>
    ) : null;
  // одна и та же карточка до и после подписи: она переезжает над списком, а не открывается заново
  const card = opened ? (
    <div key={`card-${opened}`} className="page4__card">
      <SignatureCard documentId={opened} documentNumber={current?.number} onBankChanged={bankChanged} onAsk={ask} dense />
      {!done ? null : rows[0] ? (
        <button type="button" className="button button--secondary button--wide" onClick={() => open(rows[0].id)}>
          {t("v4.sign_next", { title: docTitle(rows[0]) })}
        </button>
      ) : (
        <p className="empty4__sub">{t("v4.sign_done_all")}</p>
      )}
    </div>
  ) : null;

  return (
    <div className="page4" ref={page}>
      <header className="page4__head">
        <h1 className="page4__title">{t("v4.tabs.sign_long")}</h1>
        {rows.length ? <span className="count-badge num">{rows.length}</span> : null}
      </header>
      <SignAll docs={rows} />
      {ready && docs.length === 0 && !done ? (
        <section className="tile4 empty4">
          <Art name="shield" size={104} />
          <p className="empty4__title">{t("v4.sign_none")}</p>
          <p className="empty4__sub">{t("v4.sign_none_sub")}</p>
          <Link className="button button--secondary" to="/">
            {t("v4.ask_assistant")}
          </Link>
        </section>
      ) : null}
      {done ? [card, list, paused] : [list, paused, card]}
    </div>
  );
}
