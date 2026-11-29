import { Link } from "react-router";
import type { Document } from "../contracts/bank";
import { BankText } from "../components/BankText";
import { awaitingHuman } from "../components/BankRail";
import { docTitle } from "../components/docTitle";
import { Icon, type IconName } from "../components/Icon";
import { Money } from "../components/Money";
import { StatusBadge } from "../components/StatusBadge";
import { formatDate } from "../format/date";
import { useShell } from "../shell/ShellContext";
import { AskBar } from "./AskBar";
import { AssistantSays } from "./AssistantSays";
import { formatMoney } from "../format/money";
import { t } from "../texts";

/** Плитки быстрых платежей: каждая открывает разговор с начатой фразой — готовит помощник, подписываете вы. */
type QuickKey = "requisites" | "invoice" | "self" | "budget" | "salary";
const QUICK: { key: QuickKey; icon: IconName; tone: string }[] = [
  { key: "requisites", icon: "documents", tone: "suppliers" },
  { key: "invoice", icon: "camera", tone: "rent" },
  { key: "self", icon: "transfer", tone: "groceries" },
  { key: "budget", icon: "shield", tone: "taxes" },
  { key: "salary", icon: "statement", tone: "salary" },
];

/**
 * «Платежи и документы» по донорам (docs/17: ряд плиток «избранное», список с круглыми значками и подзаголовками):
 * сверху — что можно поручить помощнику, ниже — что ждёт подписи и что уже ушло в банк.
 */
export function PaymentsScreen() {
  const { overview, draft, reloadOverview } = useShell();
  const docs = overview.status === "ready" ? overview.data.documents : [];
  const waiting = awaitingHuman(docs);
  const recent = docs.filter((d) => !waiting.includes(d)).slice(0, 12); // ждущие подписи — в колонке и во вкладке «Подпись»

  return (
    <div className="page4 pay4">
      <header className="page4__head">
        <h1 className="page4__title">{t("v4.nav.payments")}</h1>
      </header>
      {overview.status === "ready" ? <PaymentsSays waiting={waiting.filter((d) => !d.fraud_hold)} executed={docs.filter((d) => d.status === "EXECUTED").length} /> : null}
      <AskBar placeholder={t("v4.ask_short")} />

      <section aria-labelledby="pay4-quick">
        <h2 className="sect4" id="pay4-quick">
          {t("v4.pay.quick_title")}
        </h2>
        <ul className="quick4">
          {QUICK.map((q) => (
            <li key={q.key}>
              <button type="button" className="quick4__tile" onClick={() => draft(t(`v4.pay.quick_ask.${q.key}`))}>
                <span className="quick4__icon" data-tone={q.tone}>
                  <Icon name={q.icon} size={22} />
                </span>
                <span className="quick4__label">{t(`v4.pay.quick.${q.key}`)}</span>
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


      <section className="tile4" aria-labelledby="pay4-recent">
        <header className="tile4__head">
          <h2 className="tile4__title" id="pay4-recent">
            {t("v4.pay.recent_title")}
          </h2>
        </header>
        {overview.status === "ready" && recent.length === 0 ? <p className="tile4__empty">{t("v4.pay.recent_none")}</p> : null}
        <ul className="rows4">
          {recent.map((d) => (
            <li key={d.id}>
              <DocRow doc={d} to={`/documents/${encodeURIComponent(d.id)}`} tone={d.status === "REJECTED" ? "danger" : "groceries"} icon={d.status === "REJECTED" ? "alert" : "documents"} />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function DocRow({ doc, to, tone, icon }: { doc: Document; to: string; tone: string; icon: IconName }) {
  const face = doc.payee?.name ? faceOf(doc.payee.name) : null;
  const kind = kindIcon(doc);
  const legal = doc.payee?.name ? splitLegal(doc.payee.name) : null;
  return (
    <Link className="row4" to={to}>
      {kind ? (
        <span className="row4__icon row4__kind" data-kind={kind} aria-hidden="true">
          <Icon name={kind} size={20} />
        </span>
      ) : face ? (
        <span className="row4__icon row4__face" data-face={face.tone} aria-hidden="true">
          {face.letters}
        </span>
      ) : (
        <span className="row4__icon" data-tone={tone}>
          <Icon name={icon} size={18} />
        </span>
      )}
      <span className="row4__text">
        <span className="row4__title">{legal ? <BankText value={legal.short} /> : doc.payee?.name ? <BankText value={doc.payee.name} /> : docTitle(doc)}</span>
        <span className="row4__sub num">
          {legal?.form ? `${legal.form} · ` : ""}№ {doc.number}
        </span>
      </span>
      <span className="row4__side">
        {doc.amount ? (
          <span className="row4__amount">
            <Money amount={doc.total_debit ?? doc.amount} currency={doc.currency ?? undefined} />
          </span>
        ) : null}
        <span className="row4__date num">{formatDate(doc.created_at)}</span>
        <StatusBadge status={doc.status} />
      </span>
      <Icon name="chevron-right" size={18} className="row4__go" />
    </Link>
  );
}

/** Цвета лиц — из цветов категорий: один получатель — всегда один цвет. */
const FACES = ["travel", "fuel", "groceries", "cafe", "rent", "taxes"] as const;

/**
 * Лицо получателя (круг 2: «тонкие контуры одного значка» у всех строк): буквы имени без формы собственности и
 * кавычек — как аватар в мессенджере; цвет — по имени, постоянный.
 */
export function faceOf(name: string): { letters: string; tone: string } {
  const clean = name
    .replace(/^(ООО|ОАО|ЗАО|ОДО|ЧУП|ЧТУП|УП|РУП|ИП)\s+/u, "")
    .replace(/[«»"'„“]/g, "")
    .trim();
  const words = clean.split(/[\s-]+/).filter(Boolean);
  const second = words.length > 1 && /^[А-ЯЁA-Z]/.test(words[1]) ? words[1][0] : "";
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return { letters: ((words[0]?.[0] ?? "?") + second).toUpperCase(), tone: FACES[h % FACES.length] };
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

/** Что помощник видит в документах — первой строкой экрана; дальше — данные банка, из которых это видно. */
function PaymentsSays({ waiting, executed }: { waiting: Document[]; executed: number }) {
  const first = waiting[0];
  if (!first) {
    return (
      <AssistantSays>
        <p>{t("v4.pay.says_none", { count: String(executed) })}</p>
      </AssistantSays>
    );
  }
  const payee = first.payee?.name ? splitLegal(first.payee.name).short : t("v4.document");
  const amount = formatMoney(first.total_debit ?? first.amount ?? "0", first.currency ?? "BYN");
  return (
    <AssistantSays
      actions={
        <Link className="chip chip--strong" to={`/sign?doc=${encodeURIComponent(first.id)}`}>
          {t("v4.brief.open")}
        </Link>
      }
    >
      <p>{t(waiting.length > 1 ? "v4.brief.waiting_many" : "v4.brief.waiting", { payee, amount, count: String(waiting.length) })}</p>
    </AssistantSays>
  );
}

/** Значок по типу платежа (круг 5: «у образца у каждого пункта свой значок»): налоги и взносы, аренда, связь,
 *  бухгалтерия, зарплата; остальное — лицо получателя буквами. */
function kindIcon(doc: Document): IconName | null {
  const text = `${doc.payee?.name ?? ""} ${doc.fields?.purpose ?? ""}`.toLowerCase();
  if (doc.type === "budget_payment" || /фсзн|имнс|налог|взнос/u.test(text)) return "cat-taxes";
  if (/аренд/u.test(text)) return "cat-rent";
  if (/связ|интернет|телефон/u.test(text)) return "cat-telecom";
  if (/бухгалтер|учёт|учет/u.test(text)) return "receipt";
  if (/зарплат|заработн/u.test(text)) return "cat-salary";
  return null;
}
