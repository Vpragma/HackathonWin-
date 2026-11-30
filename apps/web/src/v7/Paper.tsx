import type { ComponentPropsWithoutRef, ReactNode } from "react";
import { Link, type LinkProps } from "react-router";
import { BankText } from "../components/BankText";
import { NBSP, splitAmount, MINUS } from "../format/money";
import { t } from "../texts";
import { BankSign, Flag, Net, Tick } from "./marks";
import { bankName } from "../bankChoice";
import { assistantName, useFace } from "../v4/face";

/** Состояние листа видно с метра: черновик — пунктир и светлое число, готовый — сплошная шапка, остановленный — гаснет. */
export type PaperState = "draft" | "ready" | "signed" | "stopped" | "void";

interface PaperProps extends ComponentPropsWithoutRef<"article"> {
  state?: PaperState;
  /** Обычный блок вместо article (внутри другой карточки). */
  plain?: boolean;
}

/** Лист. Внутри — шапка, число, графы, место подписи, полоса действия; прежние компоненты на листе перекрашиваются сами. */
export function Paper({ state = "ready", plain, className, children, ...rest }: PaperProps) {
  const cls = ["p7", className].filter(Boolean).join(" ");
  return plain ? (
    <div className={cls} data-state={state} {...(rest as ComponentPropsWithoutRef<"div">)}>
      {children}
    </div>
  ) : (
    <article className={cls} data-state={state} {...rest}>
      {children}
    </article>
  );
}

/** Шапка бланка чернилами банка: что за документ, номер, дата, банк. seed — из чего растёт сетка (обычно номер). */
export function PaperHead({ title, number, date, note, as: As = "h3", id, seed }: { title: string; number?: string | null; date?: string | null; note?: ReactNode; as?: "h1" | "h2" | "h3" | "p"; id?: string; seed?: string }) {
  return (
    <header className="p7-head">
      <Net seed={seed ?? `${number ?? ""}${title}`} />
      <BankSign className="p7-head__sign" size={40} />
      <As className="p7-head__title" id={id}>
        <BankText value={title} />
        {number ? <span className="num">{` №${NBSP}${number}`}</span> : null}
      </As>
      <p className="p7-head__sub">{note ?? [bankName(), date].filter(Boolean).join(" · ")}</p>
    </header>
  );
}

/** Ступень кегля по числу цифр до запятой: до 999, до 9 999, до 999 999 и больше. */
export function amountStep(amount: string): 0 | 1 | 2 | 3 {
  const digits = splitAmount(amount).integer.replace(/\D/g, "").length;
  return digits <= 3 ? 0 : digits <= 4 ? 1 : digits <= 6 ? 2 : 3;
}

/** Главное число листа. Размер — от ширины листа и ступени: 12 900 000,00 помещается на 360, разделитель тысяч виден. */
/** `name` — как число читает диктор: целиком и в принятом виде («Доступно: 3 870,40 BYN»), а не по кускам. */
export function PaperAmount({ amount, currency = "BYN", words, label, showPlus, className, name }: { amount: string; currency?: string | null; words?: string | null; label?: ReactNode; showPlus?: boolean; className?: string; name?: string }) {
  const { sign, integer, fraction } = splitAmount(amount);
  const s = sign === "-" ? MINUS : sign === "+" || showPlus ? "+" : "";
  const groups = integer.split(NBSP);
  return (
    <div className={["p7-amount", className].filter(Boolean).join(" ")} data-step={amountStep(amount)}>
      {label ? <p className="p7-label">{label}</p> : null}
      <p className="p7-amount__n amount" role={name ? "img" : undefined} aria-label={name}>
        {s}
        {groups.map((g, i) => (
          <span key={i} className="p7-amount__g">
            {i ? NBSP : ""}
            {g}
          </span>
        ))}
        <span className="p7-amount__k">,{fraction}</span>
        {currency ? <span className="p7-amount__c">{`${NBSP}${currency}`}</span> : null}
      </p>
      {words ? <p className="p7-amount__words">{words}</p> : null}
    </div>
  );
}

export function PaperCells({ children, className }: { children: ReactNode; className?: string }) {
  return <dl className={["p7-cells", className].filter(Boolean).join(" ")}>{children}</dl>;
}

/**
 * Графа: подпись и значение. `half` — две в ряд, `check` — галочка Писаря и что он проверил, `ask` — пустая графа, которую
 * заполняете вы (рамка чернилами и закладка), `empty` — ещё не заполнена.
 */
export function PaperCell({ label, children, sub, check, half, ask, empty, size = "text" }: { label: ReactNode; children?: ReactNode; sub?: ReactNode; check?: string; half?: boolean; ask?: boolean; empty?: boolean; size?: "name" | "text" }) {
  return (
    <div className="p7-cell" data-half={half ? "true" : undefined} data-ask={ask ? "true" : undefined} data-empty={empty ? "true" : undefined}>
      <dt className="p7-label">{label}</dt>
      <dd className="p7-cell__v" data-size={size}>
        {ask ? <i className="p7-caret" /> : null}
        {children}
        {sub ? <span className="p7-cell__sub">{sub}</span> : null}
      </dd>
      {check ? <Tick label={check} /> : null}
      {ask ? <Flag /> : null}
    </div>
  );
}

/** Место подписи: слева рука Писаря, справа ваша черта с закладкой. how — «Как я это сделал»; signed — росчерк, кто и когда. */
export function PaperPlace({ by, print, byLabel, how, flag = false, signed, human }: { by?: ReactNode; /** Подготовил не помощник: кто — печатными буквами, без его руки. */ print?: ReactNode; byLabel?: string; how?: ReactNode; flag?: boolean; signed?: ReactNode; human?: ReactNode }) {
  const face = useFace();
  return (
    <div className="p7-place">
      <div className="p7-place__by">
        <span className="p7-label">{byLabel ?? t("v7.prepared")}</span>
        {print ? <span className="p7-print">{print}</span> : <span className="p7-hand">{by ?? assistantName(face.id)}</span>}
        {how}
      </div>
      <div className="p7-place__you">
        <span className="p7-label">{human ?? t("v7.your_sign")}</span>
        {signed ?? <span className="p7-rule" />}
        {flag ? <Flag /> : null}
      </div>
    </div>
  );
}

/** Полоса действия — нижний край листа. Одна на экран. */
export function PaperStrip({ className, ...rest }: ComponentPropsWithoutRef<"button">) {
  return <button type="button" className={["p7-strip", className].filter(Boolean).join(" ")} {...rest} />;
}
export function PaperStripLink({ className, ...rest }: LinkProps) {
  return <Link className={["p7-strip", typeof className === "string" ? className : ""].filter(Boolean).join(" ")} {...rest} />;
}

/** Тихая строка под полосой: «Изменить», «Отменить»; справа — кто исполнит. */
export function PaperQuiet({ children, bank }: { children?: ReactNode; bank?: boolean }) {
  return (
    <div className="p7-quiet">
      {children}
      {bank ? <span className="p7-quiet__bank">{t("v7.executes", { bank: bankName() })}</span> : null}
    </div>
  );
}

/** Отрыв корешка: между документом и вашей частью. Одинаковые отверстия в обеих темах. */
export function Perforation() {
  return <div className="p7-perf" aria-hidden="true" />;
}

/** Прошлый лист строкой: «№ 57 · Белмебельторг · 1 251,20 · подписано». */
export function PaperRow({ number, name, amount, status, to, onClick }: { number?: string | null; name: ReactNode; amount?: ReactNode; status?: ReactNode; to?: string; onClick?: () => void }) {
  const body = (
    <>
      <span className="p7-row__t">
        <span className="p7-row__n">{name}</span>
        <span className="p7-row__s">{[number ? `№${NBSP}${number}` : null, status].filter(Boolean).map((x, i) => (
          <span key={i}>{i ? " · " : ""}{x}</span>
        ))}</span>
      </span>
      {amount ? <span className="p7-row__a amount">{amount}</span> : null}
    </>
  );
  return to ? (
    <Link className="p7-row p7-scope" to={to}>{body}</Link>
  ) : onClick ? (
    <button type="button" className="p7-row p7-scope" onClick={onClick}>{body}</button>
  ) : (
    <div className="p7-row p7-scope">{body}</div>
  );
}

/** Край следующих бумаг под листом: число, имя первой, сумма, закладка. Пять бумаг — всё равно один край. */
export function PaperEdge({ to, title, sub, amount, flag = true }: { to: string; title: ReactNode; sub?: ReactNode; amount?: ReactNode; flag?: boolean }) {
  return (
    <Link className="p7-edge p7-scope" to={to}>
      <span className="p7-row__t">
        <span className="p7-row__n">{title}</span>
        {sub ? <span className="p7-row__s">{sub}</span> : null}
      </span>
      {amount ? <span className="p7-row__a amount">{amount}</span> : null}
      {flag ? <Flag /> : null}
    </Link>
  );
}
