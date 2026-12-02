// «Окно в приложение» (запись человека 02.12 07:40, А): ответ остаётся в чате, а в нём — живой уменьшенный экран
// приложения в рамке телефона, кадрированный на нужное и с той же подсветкой «Нашёл помощник», что на самом экране.
// Весь блок — одна кнопка; нажатие раскрывает экран целиком (до 300 мс, «уменьшить движение» — сразу) с тем же
// отбором, а сверху — полоса «← К разговору». Экранному диктору — подпись окна, уменьшенный экран от него скрыт.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Route, Routes, useNavigate } from "react-router";

import { A, attr, type Doc } from "./api";
import { DocumentCard, Documents, StatusLine, DOC_TITLE } from "./Documents";
import { AccountSettings, cents, fromCents, operationsOf, OperationRow, Requisites, shortName, Statement } from "./Home";
import { ActionLog, BankDay, BankRequisites, Profile } from "./More";
import { Privacy } from "./Privacy";
import { useTz } from "./TzApp";
import { Icon, iban, isoDay, money } from "./ui";

/** Действие интерфейса, которое несёт ответ: какой экран, с какими параметрами и что подсветить. */
export type Win =
  | { kind: "money" }
  | { kind: "docs"; ids: number[] }
  | { kind: "draft"; id: string; from?: string }
  | { kind: "statement"; account: string; from?: string; to?: string; all?: boolean }
  | { kind: "screen"; to: string };

const SCREEN_W = 390; // окно рисует экран телефона этой ширины и уменьшает его до ширины ответа

export function routeOf(w: Win): string {
  if (w.kind === "screen") return w.to;
  if (w.kind === "money") return "/tz";
  if (w.kind === "docs") return w.ids.length === 1 ? `/tz/documents/${w.ids[0]}` : `/tz/documents?ids=${w.ids.join(",")}`;
  if (w.kind === "draft") return `/tz/create/payment?doc=${w.id}&step=4`;
  const q = new URLSearchParams();
  if (w.from) q.set("from", w.from);
  if (w.to) q.set("to", w.to);
  return `/tz/statement/${w.account}${q.size ? `?${q}` : ""}`;
}

function ddmm(iso?: string): string {
  return iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)}` : "";
}

/** Подпись окна одной строкой: значок раздела, название и состояние. */
/** Разделы, которые окно рисует по адресу настоящим экраном (запись 07:40, Б): значок и название. */
const SCREENS: [RegExp, string, string][] = [
  [/^\/tz\/requisites\//, "share", "Реквизиты счёта"],
  [/^\/tz\/statement\//, "statement", "Выписка по счёту"],
  [/^\/tz\/accounts/, "gear", "Настройка счетов · «Сохранить» — ваша кнопка"],
  [/^\/tz\/profile/, "person", "Профиль организации"],
  [/^\/tz\/actions/, "book", "Журнал действий"],
  [/^\/tz\/bank-day/, "clock", "Банковский день"],
  [/^\/tz\/bank/, "statement", "Реквизиты банка"],
  [/^\/tz\/privacy/, "shield", "Как защищены данные"],
  [/^\/tz\/documents\?tab=rejected/, "docs", "Документы · Отказанные"],
  [/^\/tz\/documents\?tab=drafts/, "docs", "Документы · Черновики"],
  [/^\/tz\/documents\/(\d+)/, "docs", "Документ"],
];

function captionOf(w: Win, found: number, total?: string): [string, string] {
  if (w.kind === "screen") {
    const hit = SCREENS.find(([rx]) => rx.test(w.to));
    const doc = /^\/tz\/documents\/(\d+)/.exec(w.to)?.[1];
    return [hit?.[1] ?? "docs", doc ? `Документ № ${doc}` : (hit?.[2] ?? "Раздел приложения")];
  }
  if (w.kind === "money") return ["home", `Главная · счета${total ? ` · ${total} BYN` : ""}`];
  if (w.kind === "docs") return ["docs", w.ids.length === 1 ? `Документы · № ${w.ids[0]}` : `Документы · нашёл ${found}`];
  if (w.kind === "draft") return ["plus", `Платёж № ${w.id} · последний шаг, ждёт подписи`];
  return ["statement", `Выписка${w.all ? " · все счета" : ""}${w.from ? ` · ${ddmm(w.from)}–${ddmm(w.to)}` : ""}`];
}

export function AppWindow({ win }: { win: Win }) {
  const tz = useTz();
  const navigate = useNavigate();
  const box = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(0.6);
  const [height, setHeight] = useState(0);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const fit = () => {
      const s = el.clientWidth / SCREEN_W || 0.6;
      setScale(s);
      setHeight((inner.current?.scrollHeight ?? 0) * s);
    };
    fit();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    if (inner.current) ro.observe(inner.current);
    return () => ro.disconnect();
  }, []);

  const found = win.kind === "docs" ? win.ids.filter((id) => tz.docs.some((d) => d.id === id)).length : 0;
  const listed = tz.accounts.filter((a) => a.listed);
  const known = listed.map((a) => tz.balances[a.number]).filter((b): b is { amount: string } => Boolean(b && "amount" in b));
  const total = known.length ? money(fromCents(known.reduce((s, b) => s + cents(b.amount), 0))) : undefined;
  const [icon, caption] = captionOf(win, found, total);

  const open = () => {
    const go = () => navigate(routeOf(win), { state: { fromChat: true } });
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const doc = document as Document & { startViewTransition?: (cb: () => void) => unknown };
    if (!reduce && doc.startViewTransition) doc.startViewTransition(go);
    else go();
  };

  return (
    <div className={`tz-win tz-win--${win.kind}`}>
      {/* уменьшенный экран — картинка: диктору не читается, внутри ничего не нажимается */}
      <div className="tz-win__screen" ref={box} aria-hidden="true" style={{ height: height ? Math.min(height, MAX_H[win.kind]) : undefined }}>
        <div className="tz-win__inner" ref={inner} inert style={{ width: SCREEN_W, transform: `scale(${scale})` }}>
          <Screen win={win} />
        </div>
      </div>
      {/* весь блок — одна кнопка: область подписи растянута на окно целиком (.tz-win__cap::after) */}
      <button type="button" className="tz-win__cap" onClick={open} aria-label={`${caption}. Открыть`}>
        <Icon name={icon} size={18} />
        <span className="tz-win__title">{caption}</span>
        <span className="tz-win__open">Открыть</span>
      </button>
    </div>
  );
}

/** Сколько окна видно (после уменьшения): дальше экран обрезан мягкой тенью — это кадр, а не весь экран. */
const MAX_H: Record<Win["kind"], number> = { money: 210, docs: 260, draft: 300, statement: 250, screen: 260 };

function Screen({ win }: { win: Win }): ReactNode {
  if (win.kind === "screen") return <RouteScreen to={win.to} />;
  if (win.kind === "money") return <MoneyScreen />;
  if (win.kind === "docs") return <DocsScreen ids={win.ids} />;
  if (win.kind === "draft") return <DraftScreen id={win.id} from={win.from} />;
  return <StatementScreen account={win.all ? undefined : win.account} from={win.from} to={win.to} />;
}

function MoneyScreen() {
  const tz = useTz();
  const listed = tz.accounts.filter((a) => a.listed);
  const known = listed.map((a) => tz.balances[a.number]).filter((b): b is { amount: string } => Boolean(b && "amount" in b));
  const total = fromCents(known.reduce((s, b) => s + cents(b.amount), 0));
  const name = tz.client ? shortName(tz.client.name, tz.client) : tz.session.name;
  return (
    <div className="tz-home tz-home--total tz-win__home">
      <header className="tz-home__head">
        <div className="tz-org tz-org--static">
          <span className="tz-avatar" aria-hidden="true">
            <i />
          </span>
          <strong>{name}</strong>
        </div>
      </header>
      <section className="tz-acc tz-acc--total tz-win__glow">
        <p className="tz-acc__kind">Всего доступно на счетах:</p>
        <p className="tz-acc__sum">
          {money(total)} <small>BYN</small>
        </p>
        <p className="tz-acc__note">Счетов: {listed.length}</p>
      </section>
      <div className="tz-acc__actions">
        <button type="button">
          <Icon name="share" />
          <span>Реквизиты</span>
        </button>
        <button type="button">
          <Icon name="statement" />
          <span>Выписка</span>
        </button>
      </div>
    </div>
  );
}

function DocCard({ d }: { d: Doc }) {
  return (
    <div className="tz-card tz-doc is-found">
      <span className="tz-doc__top">
        <StatusLine doc={d} />
      </span>
      <strong className="tz-doc__sum">
        {attr(d, A.amount) ? money(attr(d, A.amount)) : "0,00"} <small>BYN</small>
      </strong>
      <span className="tz-doc__kind">{DOC_TITLE}</span>
      <span className="tz-doc__payee">{attr(d, A.payee)}</span>
      <span className="tz-doc__purpose">{attr(d, A.purpose)}</span>
    </div>
  );
}

function DocsScreen({ ids }: { ids: number[] }) {
  const tz = useTz();
  const docs = ids.map((id) => tz.docs.find((d) => d.id === id)).filter((d): d is Doc => Boolean(d));
  return (
    <div className="tz-docs tz-win__docs">
      <header className="tz-top tz-top--flat tz-top--solo">
        <div className="tz-top__title">
          <h1>Статусы документов</h1>
        </div>
      </header>
      <div className="tz-chips">
        <button type="button" className="is-on">
          Все
        </button>
        <button type="button">Исполненные</button>
        <button type="button">На подпись</button>
      </div>
      <div className="tz-found">
        <span>Нашёл помощник: {docs.length}</span>
      </div>
      {docs.slice(0, 3).map((d) => (
        <DocCard key={d.id} d={d} />
      ))}
    </div>
  );
}

function DraftScreen({ id, from }: { id: string; from?: string }) {
  const tz = useTz();
  const d = tz.docs.find((x) => String(x.id) === id);
  const known = d ? tz.directory.some((c) => c.name === attr(d, A.payee)) : false;
  const said = from ? `из платежа № ${from}` : "из вашей просьбы";
  const rows: [string, string, string][] = d
    ? [
        ["Получатель", attr(d, A.payee), known ? "из справочника" : "из вашей просьбы"],
        ["Сумма", `${money(attr(d, A.amount))} BYN`, said],
        ["Назначение платежа", attr(d, A.purpose), said],
        ["Счет получателя", iban(attr(d, A.payeeAccount)), known ? "из справочника" : "из вашей просьбы"],
        ["Со счета", iban(attr(d, A.account)), "ваш счёт"],
      ]
    : [];
  return (
    <div className="tz-page tz-win__form">
      <header className="tz-top tz-top--flat tz-top--solo">
        <div className="tz-top__title">
          <h1>Платежное поручение (BYN) внутри РБ</h1>
        </div>
      </header>
      <ol className="tz-steps">
        {["Получатель", "Плательщик", "Назначение", "Проверка"].map((t, i) => (
          <li key={t} className={i === 3 ? "is-on" : "is-done"}>
            <button type="button">
              <i>{i + 1}</i>
              {i === 3 ? <span>{t}</span> : null}
            </button>
          </li>
        ))}
      </ol>
      <h2 className="tz-h">Проверьте документ № {id}</h2>
      <div className="tz-card tz-rows tz-win__glow">
        {rows.map(([label, value, mark]) => (
          <div key={label} className="tz-row">
            <span>{label}</span>
            <strong>{value}</strong>
            <em className="tz-win__mark">{mark}</em>
          </div>
        ))}
      </div>
    </div>
  );
}

function StatementScreen({ account, from, to }: { account?: string; from?: string; to?: string }) {
  const tz = useTz();
  const rows = operationsOf(tz.docs, account, tz.incomes).filter((d) => {
    const day = isoDay(attr(d, A.executed) || attr(d, A.date));
    return (!from || day >= from) && (!to || day <= to);
  });
  const paid = rows.filter((d) => !tz.incomes.includes(d));
  const sum = fromCents(paid.reduce((s, d) => s + cents(attr(d, A.amount)), 0));
  return (
    <div className="tz-page tz-win__statement">
      <header className="tz-top tz-top--flat tz-top--solo">
        <div className="tz-top__title">
          <h1>Выписка по счету</h1>
          <p>{account ? iban(account) : "Все счета организации"}</p>
        </div>
      </header>
      <p className="tz-total tz-win__glow">
        Списаний: {paid.length} на {money(sum)} BYN
      </p>
      <div className="tz-card tz-oplist">
        {paid.slice(0, 4).map((d) => (
          <OperationRow key={d.id} doc={d} />
        ))}
      </div>
    </div>
  );
}

/** Настоящий экран раздела по адресу: те же компоненты, данные и параметры, что откроются по нажатию. Маршруты —
 *  относительно «/tz/*», внутри которого живёт помощник. */
function RouteScreen({ to }: { to: string }) {
  const [path, search = ""] = to.split("?");
  return (
    <Routes location={{ pathname: path, search: search ? `?${search}` : "", hash: "", state: null, key: "win" }}>
      <Route path="requisites/:account" element={<Requisites />} />
      <Route path="statement/:account" element={<Statement />} />
      <Route path="accounts" element={<AccountSettings />} />
      <Route path="profile" element={<Profile />} />
      <Route path="actions" element={<ActionLog />} />
      <Route path="bank" element={<BankRequisites />} />
      <Route path="bank-day" element={<BankDay />} />
      <Route path="privacy" element={<Privacy />} />
      <Route path="documents" element={<Documents />} />
      <Route path="documents/:id" element={<DocumentCard />} />
      <Route path="*" element={null} />
    </Routes>
  );
}