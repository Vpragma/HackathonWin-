import { Link } from "react-router";
import type { Document } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { OWN_MOVES } from "../sign/DocDetails";
import { awaitingHuman } from "../components/BankRail";
import { docTitle } from "../components/docTitle";
import type { IconName } from "../components/Icon";
import { Money } from "../components/Money";
import { StatusBadge } from "../components/StatusBadge";
import { formatDate } from "../format/date";
import { useShell } from "../shell/ShellContext";
import { BackToBank } from "./BackToBank";
import { t } from "../texts";
import { EmptyNote } from "./Art";
import { AssistantSays } from "./AssistantSays";
import { Duo, duoOf, type DuoName } from "./Duo";

/** Плитки быстрых платежей: каждая открывает разговор с начатой фразой — готовит помощник, подписываете вы. */
type QuickKey = "requisites" | "invoice" | "repeat" | "self" | "budget" | "salary";
const QUICK: { key: QuickKey; duo: DuoName }[] = [
  { key: "requisites", duo: "document" },
  { key: "invoice", duo: "scan" },
  { key: "repeat", duo: "repeat" },
  { key: "self", duo: "card" },
  { key: "budget", duo: "bank" },
  { key: "salary", duo: "salary" },
];

/**
 * «Платежи и документы» по донорам (docs/17): сверху — что можно поручить помощнику, плитками с предметами (образец
 * «Город»), ниже — что уже ушло в банк, строками с залитыми кругами (образец белорусского банка).
 */
export function PaymentsScreen() {
  const { overview, draft, reloadOverview } = useShell();
  const docs = overview.status === "ready" ? overview.data.documents : [];
  const waiting = awaitingHuman(docs);
  const recent = docs.filter((d) => !waiting.includes(d)).slice(0, 12); // ждущие подписи — в колонке и во вкладке «Подпись»

  return (
    <div className="page4 pay4">
      <header className="page4__head">
        <BackToBank />
        <h1 className="page4__title">{t("v4.nav.payments")}</h1>
      </header>

      <AssistantSays status={false}>
        <p>{t("v6.pay.says")}</p>
      </AssistantSays>

      <section aria-label={t("v4.pay.quick_title")}>
        <ul className="quick6">
          {QUICK.map((q) => (
            <li key={q.key}>
              <button type="button" className="quick6__tile" onClick={() => draft(t(`v4.pay.quick_ask.${q.key}`))}>
                <Duo name={q.duo} size={28} />
                <span className="quick6__label">
                  {t(`v4.pay.quick.${q.key}`)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </section>

      {overview.status === "error" ? (
        <div className="notice notice--danger" role="alert">
          <p>{t("home.load_error")}</p>
          <button type="button" className="button button--secondary" onClick={reloadOverview}>
            {t("actions.retry")}
          </button>
        </div>
      ) : null}

      <section className="tile4 p7-scope" aria-labelledby="pay4-recent">
        <header className="tile4__head">
          <h2 className="tile4__title" id="pay4-recent">
            {t("v4.pay.recent_title")}
          </h2>
        </header>
        {overview.status === "ready" && recent.length === 0 ? <EmptyNote art="document">{t("v4.pay.recent_none")}</EmptyNote> : null}
        <ul className="rows4">
          {recent.map((d) => (
            <li key={d.id}>
              <DocRow doc={d} to={`/documents/${encodeURIComponent(d.id)}`} />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

/** Строка документа: значок по виду платежа, кому, дата и номер, сумма. Полное имя получателя — в подсказке и документе. */
export function DocRow({ doc, to }: { doc: Document; to: string }) {
  // перевод себе, обмен, депозит: получатель — сам человек, поэтому строка называет дело, а не его имя
  const full = OWN_MOVES.has(doc.type ?? "") ? null : (doc.payee?.name ?? null);
  return (
    <Link className="row4" to={to} title={full ?? undefined}>
      <span className="row4__icon" aria-hidden="true">
        <Duo name={duoOf(doc.status === "REJECTED" ? "alert" : kindIcon(doc))} size={22} />
      </span>
      <span className="row4__text">
        <span className="row4__title">{full ? <BankText value={payeeShort(full)} /> : docTitle(doc)}</span>
        <span className="row4__sub num">
          {`${formatDate(doc.created_at)} · № ${doc.number}`}
        </span>
      </span>
      <span className="row4__side">
        {doc.amount ? (
          <span className="row4__amount">
            <Money amount={doc.total_debit ?? doc.amount} currency={doc.currency ?? undefined} />
          </span>
        ) : null}
        <StatusBadge status={doc.status} />
      </span>
    </Link>
  );
}

const LEGAL = /^(ООО|ОАО|ЗАО|ОДО|ЧУП|ЧТУП|УП|РУП|ИП)\s+/u;

/** «ООО «Белмебельторг»» → форма «ООО» и имя «Белмебельторг»: крупно — имя, форма — в подстрочке (круг 3: «ООО» одно в строке). */
export function splitLegal(name: string): { form: string | null; short: string } {
  const m = LEGAL.exec(name);
  if (!m) return { form: null, short: name };
  const rest = name.slice(m[0].length).trim();
  const unquoted = /^«[^«»]+»$/u.test(rest) ? rest.slice(1, -1) : rest;
  return { form: m[1], short: unquoted };
}

/** Имя получателя в строке списка — в одну строку: «Отдел ФСЗН Ленинского района» → «ФСЗН, Ленинский район» не влезает,
 *  поэтому у фонда и налоговой — само ведомство; полное имя — в документе. */
export function payeeShort(name: string): string {
  if (/ФСЗН/u.test(name)) return "ФСЗН";
  if (/ИМНС|Инспекция МНС/u.test(name)) return "ИМНС";
  return splitLegal(name).short;
}

/** Значок по типу платежа (круг 5: «у образца у каждого пункта свой значок»): налоги и взносы, аренда, связь,
 *  бухгалтерия, зарплата; остальное — поставщик. Буквы вместо значка нет ни у кого (12.15: значки в одной манере). */
export function kindIcon(doc: Document): IconName {
  const text = `${doc.payee?.name ?? ""} ${doc.fields?.purpose ?? ""}`.toLowerCase();
  if (doc.type === "budget_payment" || /фсзн|имнс|налог|взнос/u.test(text)) return "cat-taxes";
  if (/аренд/u.test(text)) return "cat-rent";
  if (/связ|интернет|телефон/u.test(text)) return "cat-telecom";
  if (/бухгалтер|учёт|учет/u.test(text)) return "receipt";
  if (/зарплат|заработн/u.test(text)) return "cat-salary";
  if (doc.type === "own_transfer") return "transfer";
  return "cat-suppliers";
}
