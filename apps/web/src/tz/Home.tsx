// Главная оболочки банка из ТЗ и экраны счёта: реквизиты, выписка, настройка счетов (кадры 001–015).
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { seen } from "./fresh";

import { A, attr, bank, type ClientRow, type Doc, statusKind } from "./api";
import { type Account, type Balance, useTz } from "./TzApp";
import { Empty, iban, Icon, isoDay, money, Page, Row, Segmented, Sheet, Skeleton } from "./ui";

/** Сумма в копейках целым числом: деньги в интерфейсе складываются без дробей с плавающей точкой. */
export function cents(value: string): number {
  const m = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(value.trim());
  if (!m) return 0;
  const n = Number(m[2]) * 100 + Number(((m[3] ?? "") + "00").slice(0, 2));
  return m[1] ? -n : n;
}

export function fromCents(value: number): string {
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  return `${sign}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}

export function shortName(name: string, client?: { type?: { nameShort?: string | null; description?: string | null } | null } | null): string {
  const long = client?.type?.description ?? "";
  const short = client?.type?.nameShort ?? "";
  return long && short && name.startsWith(long) ? `${short} ${name.slice(long.length).trim()}` : name;
}

export function accountTitle(a: Account): string {
  return a.listed ? "Текущий (расчётный) счет" : "Счёт из платежей";
}

function balanceText(b: Balance | undefined): { text: string; unit: string; note?: string } {
  if (!b) return { text: "…", unit: "" };
  if ("amount" in b) return { text: money(b.amount), unit: "BYN" };
  if ("missing" in b) return { text: "—", unit: "", note: "Остатка по счёту в данных банка нет" };
  return { text: "Остаток недоступен", unit: "", note: "Банк не ответил на запрос остатка" };
}

function failedBalance(b: Balance | undefined): boolean {
  return Boolean(b && "failed" in b);
}

function RetryBalance() {
  const tz = useTz();
  return (
    <button type="button" className="tz-acc__retry" onClick={() => void tz.reload()}>
      Повторить
    </button>
  );
}

/** «Операции» по счёту: исполненные платежи клиента и поступления на этот счёт (если банк их отдаёт), новые первыми. */
export function operationsOf(docs: Doc[], account?: string, incomes: Doc[] = [], kind: "all" | "in" | "out" = "all"): Doc[] {
  const out = kind === "in" ? [] : docs.filter((d) => statusKind(d) === "executed" && (!account || attr(d, A.account) === account));
  const come = kind === "out" ? [] : incomes.filter((d) => statusKind(d) === "executed" && (!account || attr(d, A.payeeAccount) === account));
  return [...out, ...come].sort((x, y) => (isoDay(attr(y, A.executed) || attr(y, A.date)) + y.id).localeCompare(isoDay(attr(x, A.executed) || attr(x, A.date)) + x.id));
}

export function OperationRow({ doc }: { doc: Doc }) {
  const navigate = useNavigate();
  const tz = useTz();
  if (tz.incomes.includes(doc)) {
    // поступление: плательщика называет справочник по УНП; карточки документа у клиента нет — строка не нажимается
    const payer = tz.directory.find((c) => c.unp === attr(doc, A.payerUnp))?.name ?? `Плательщик, УНП ${attr(doc, A.payerUnp) || "—"}`;
    return (
      <div className="tz-op tz-op--in">
        <span className="tz-op__main">
          <strong>{payer}</strong>
          <small>{attr(doc, A.purpose)}</small>
        </span>
        <span className="tz-op__sum">
          <strong>+{money(attr(doc, A.amount))} BYN</strong>
          <small>{attr(doc, A.date)}</small>
        </span>
      </div>
    );
  }
  return (
    <button type="button" className="tz-op" onClick={() => navigate(`/tz/documents/${doc.id}`)}>
      <span className="tz-op__main">
        <strong>{attr(doc, A.payee) || "Получатель не указан"}</strong>
        <small>{attr(doc, A.purpose)}</small>
      </span>
      <span className="tz-op__sum">
        <strong>−{money(attr(doc, A.amount))} BYN</strong>
        <small>{attr(doc, A.date)}</small>
      </span>
    </button>
  );
}

function OrgSwitch({ onClose }: { onClose: () => void }) {
  const tz = useTz();
  const [rows, setRows] = useState<ClientRow[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    bank
      .clients()
      .then(setRows)
      .catch(() => setError("Не удалось получить список организаций."));
  }, []);
  return (
    <Sheet title="Организация" onClose={onClose}>
      {error ? <p className="tz-muted">{error}</p> : null}
      {rows === null && !error ? <p className="tz-muted">Загрузка…</p> : null}
      {(rows ?? []).map((c) => (
        <button
          key={c.id}
          type="button"
          className={`tz-pick${c.id === tz.session.clientId ? " is-on" : ""}`}
          onClick={() => {
            onClose();
            if (c.id !== tz.session.clientId) void tz.enter(c.id).catch(() => tz.toast("Не удалось сменить организацию."));
          }}
        >
          <strong>{c.name}</strong>
          <small>
            № {c.id} · счетов: {c.accounts}
          </small>
        </button>
      ))}
    </Sheet>
  );
}

/** Вход к помощнику с главной: строка вопроса и подсказки из состояния клиента. */
function AskLine({ toSign }: { toSign: number }) {
  const tz = useTz();
  const navigate = useNavigate();
  const hints = [
    ...(toSign > 0 ? [[`Подписать: ${toSign}`, ""] as const] : []),
    ["Хватит до конца месяца?", "Хватит ли денег до конца месяца?"] as const,
    ["Траты за месяц", "Сколько я потратил в этом месяце?"] as const,
    ["Где мой платёж?", "Где мой платёж?"] as const,
  ].slice(0, 3);
  // «Новое — помощник»: карточка на видном месте, пока посетитель с помощником не разговаривал (запись 02.12 07:40, В)
  const fresh = !seen("talked");
  return (
    <section className={`tz-ask${fresh ? " tz-ask--new" : ""}`} aria-label="Помощник">
      {fresh ? (
        <div className="tz-ask__new">
          <em>Новое</em>
          <strong>Помощник в банке</strong>
          <p>Спросите про деньги или поручите платёж — подготовлю, вы подпишете.</p>
        </div>
      ) : null}
      <button type="button" className="tz-ask__line" onClick={() => tz.openChat()}>
        <Icon name="spark" size={20} />
        <span>Спросите или поручите…</span>
        <Icon name="mic" size={20} />
      </button>
      <div className="tz-ask__hints">
        {hints.map(([label, say]) => (
          <button key={label} type="button" onClick={() => (say ? tz.openChat(say) : navigate("/tz/documents?tab=sign"))}>
            {label}
          </button>
        ))}
      </div>
    </section>
  );
}

const TILES: [string, string][] = [
  ["Узнать кредитные возможности", "coins"],
  ["Пакеты услуг", "briefcase"],
  ["Депозиты", "coins"],
  ["Кредиты", "card"],
];

type Slide = { kind: "account"; account: Account } | { kind: "total" };

export function Home() {
  const tz = useTz();
  const navigate = useNavigate();
  const [orgs, setOrgs] = useState(false);
  const [index, setIndex] = useState(0);
  const [tab, setTab] = useState<"all" | "in" | "out">("all");
  const track = useRef<HTMLDivElement>(null);

  const slides = useMemo<Slide[]>(() => {
    const order = tz.prefs.order;
    const visible = tz.accounts
      .filter((a) => !tz.prefs.hidden.includes(a.number))
      .sort((x, y) => (order.indexOf(x.number) + 1 || 999) - (order.indexOf(y.number) + 1 || 999));
    const cards: Slide[] = visible.map((account) => ({ kind: "account", account }));
    if (visible.length === 0) return cards;
    return tz.prefs.totalFirst ? [{ kind: "total" }, ...cards] : [...cards, { kind: "total" }];
  }, [tz.accounts, tz.prefs]);
  const current = slides[Math.min(index, Math.max(slides.length - 1, 0))];
  const account = current?.kind === "account" ? current.account : undefined;

  useEffect(() => setIndex(0), [tz.session.clientId]);

  const onScroll = () => {
    const el = track.current;
    if (el && el.clientWidth) setIndex(Math.round(el.scrollLeft / el.clientWidth));
  };
  const copy = async (number: string) => {
    try {
      await navigator.clipboard.writeText(number);
      tz.toast("Номер счёта скопирован");
    } catch {
      tz.toast(`Счёт: ${number}`);
    }
  };

  const toSign = tz.docs.filter((d) => statusKind(d) === "ready").length;
  const listed = tz.accounts.filter((a) => a.listed);
  const known = listed.map((a) => tz.balances[a.number]).filter((b): b is { amount: string } => Boolean(b && "amount" in b));
  const failed = listed.filter((a) => failedBalance(tz.balances[a.number])).length;
  const waiting = listed.some((a) => tz.balances[a.number] === undefined);
  const total = fromCents(known.reduce((sum, b) => sum + cents(b.amount), 0));
  const operations = operationsOf(tz.docs, account?.number, tz.incomes, tab);
  const name = tz.client ? shortName(tz.client.name, tz.client) : tz.session.name;
  const tone = current?.kind === "total" ? "total" : `c${index % 4}`;

  return (
    <div className={`tz-home tz-home--${tone}`}>
      <header className="tz-home__head">
        <button type="button" className="tz-org" onClick={() => setOrgs(true)} aria-label="Сменить организацию">
          <span className="tz-avatar" aria-hidden="true">
            <i />
          </span>
          <strong>{name}</strong>
          <Icon name="down" size={16} />
        </button>
        <button type="button" className="tz-round" onClick={() => navigate("/tz/accounts")} aria-label="Настройка счетов">
          <Icon name="gear" size={20} />
        </button>
        <button type="button" className="tz-round" onClick={() => tz.stub("Уведомления банка в прототипе не подключены.")} aria-label="Уведомления">
          <Icon name="bell" size={20} />
        </button>
      </header>

      {tz.state === "error" ? (
        <div className="tz-card tz-gap">
          <Empty
            art="error"
            title="Банк не отвечает"
            text={tz.error}
            action={
              <button type="button" className="tz-link" onClick={() => void tz.reload()}>
                Обновить
              </button>
            }
          />
        </div>
      ) : tz.state === "loading" && !tz.client ? (
        <Skeleton rows={3} />
      ) : (
        <>
          {slides.length === 0 ? (
            <section className="tz-acc tz-acc--none">
              <p className="tz-acc__kind">Счета</p>
              <p className="tz-acc__sum">{tz.accounts.length === 0 ? "Счетов нет" : "Все счета скрыты"}</p>
              <p className="tz-acc__note">
                {tz.accounts.length === 0 ? "В данных банка у этой организации нет открытых счетов." : "Верните счета в «Настройке счетов»."}
              </p>
            </section>
          ) : (
            <>
              <div className="tz-track" ref={track} onScroll={onScroll} aria-label="Счета">
                {slides.map((s) =>
                  s.kind === "total" ? (
                    <section key="total" className="tz-acc tz-acc--total" aria-label="Всего доступно на счетах">
                      <p className="tz-acc__kind">Всего доступно на счетах:</p>
                      {known.length > 0 ? (
                        <p className="tz-acc__sum">
                          {money(total)} <small>BYN</small>
                        </p>
                      ) : (
                        <p className="tz-acc__sum tz-acc__sum--word">{waiting ? "…" : failed > 0 ? "Остаток недоступен" : "Остатка нет в данных"}</p>
                      )}
                      <p className="tz-acc__note">{known.length === listed.length ? `Счетов: ${listed.length}` : `По ${known.length} из ${listed.length} счетов`}</p>
                      {failed > 0 ? <RetryBalance /> : null}
                    </section>
                  ) : (
                    <section key={s.account.number} className="tz-acc" aria-label={`Счёт ${s.account.number}`}>
                      <p className="tz-acc__kind">{accountTitle(s.account)}</p>
                      {!s.account.listed ? <p className="tz-acc__note">В списке счетов организации его нет</p> : null}
                      <p className="tz-acc__iban">
                        {iban(s.account.number)}
                        <button type="button" onClick={() => void copy(s.account.number)} aria-label="Скопировать номер счёта">
                          <Icon name="copy" size={16} />
                        </button>
                      </p>
                      <p className={`tz-acc__sum${failedBalance(tz.balances[s.account.number]) ? " tz-acc__sum--word" : ""}`}>
                        {balanceText(tz.balances[s.account.number]).text} <small>{balanceText(tz.balances[s.account.number]).unit}</small>
                      </p>
                      {balanceText(tz.balances[s.account.number]).note ? <p className="tz-acc__note">{balanceText(tz.balances[s.account.number]).note}</p> : null}
                      {failedBalance(tz.balances[s.account.number]) ? <RetryBalance /> : null}
                    </section>
                  ),
                )}
              </div>
              <div className="tz-acc__actions">
                <button type="button" disabled={!account} onClick={() => account && navigate(`/tz/requisites/${account.number}`)}>
                  <Icon name="share" />
                  <span>Реквизиты</span>
                </button>
                <button type="button" disabled={!account} onClick={() => account && navigate(`/tz/statement/${account.number}`)}>
                  <Icon name="statement" />
                  <span>Выписка</span>
                </button>
              </div>
              <div className="tz-dots" aria-hidden="true">
                {slides.map((_, i) => (
                  <i key={i} className={i === index ? "is-on" : ""} />
                ))}
              </div>
            </>
          )}

          <AskLine toSign={toSign} />

          <div className="tz-tiles">
            <button type="button" className="tz-tile" onClick={() => navigate("/tz/documents?tab=sign")}>
              <Icon name="sign" />
              <span>
                <strong>На подпись</strong>
                <small>Новых: {toSign}</small>
              </span>
            </button>
            <button type="button" className="tz-tile" onClick={() => tz.stub("Переписка с банком в прототипе не подключена.")}>
              <Icon name="mail" />
              <span>
                <strong>Переписка</strong>
              </span>
            </button>
          </div>

          <div className="tz-ribbon" aria-label="Продукты банка">
            {TILES.map(([title, icon], i) => (
              <button key={title} type="button" className={`tz-promo tz-promo--${i % 3}`} onClick={() => tz.stub(`«${title}» в прототипе не подключено: в API банка этого раздела нет.`)}>
                <span>{title}</span>
                <Icon name={icon} size={34} />
              </button>
            ))}
          </div>

          <section className="tz-card tz-ops">
            <header className="tz-ops__head">
              <div>
                <h2>Операции по счетам</h2>
                <p>{account ? `Счёт ${iban(account.number).slice(-9)} · за всё время` : "За всё время"}</p>
              </div>
              <button
                type="button"
                className="tz-iconbtn"
                hidden={tz.accounts.length === 0}
                aria-label="Выписка с фильтрами"
                onClick={() => (account ? navigate(`/tz/statement/${account.number}`) : tz.toast("Выберите счёт: выписка строится по одному счёту"))}
              >
                <Icon name="filter" />
              </button>
            </header>
            <Segmented
              label="Вид операций"
              value={tab}
              onChange={setTab}
              options={[
                ["all", "Все"],
                ["in", "Поступления"],
                ["out", "Списания"],
              ]}
            />
            {operations.length === 0 ? (
              <Empty
                title="Операции не найдены"
                text={tab === "in" ? "Поступлений на этот счёт в данных банка нет." : undefined}
                action={
                  <button type="button" className="tz-link" onClick={() => navigate("/tz/create")}>
                    Создать платеж
                  </button>
                }
              />
            ) : (
              <div className="tz-oplist">
                {operations.slice(0, 20).map((d) => (
                  <OperationRow key={d.id} doc={d} />
                ))}
              </div>
            )}
          </section>
        </>
      )}
      {orgs ? <OrgSwitch onClose={() => setOrgs(false)} /> : null}
    </div>
  );
}

export function Requisites() {
  const tz = useTz();
  const { account = "" } = useParams();
  const c = tz.client;
  const known = tz.accounts.find((a) => a.number === account);
  const text = c
    ? [`Счёт: ${account}`, `Клиент: ${c.name}`, `УНП: ${c.unp}`, `БИК банка: ${c.branch?.bic ?? ""}`, `Банк: ${c.branch?.nameBic ?? ""}`].join("\n")
    : account;
  const share = async () => {
    try {
      if (navigator.share) await navigator.share({ title: "Реквизиты счёта", text });
      else {
        await navigator.clipboard.writeText(text);
        tz.toast("Реквизиты скопированы");
      }
    } catch {
      tz.toast("Поделиться не получилось — реквизиты на экране");
    }
  };
  return (
    <Page
      title="Реквизиты счета"
      back="/tz"
      footer={
        <button type="button" className="tz-primary" onClick={() => void share()} disabled={!c || !known}>
          Поделиться
        </button>
      }
    >
      {!c ? (
        <Skeleton rows={1} />
      ) : !known ? (
        <div className="tz-card">
          <Empty title="Счёт не найден" text="Такого счёта у организации нет." />
        </div>
      ) : (
        <div className="tz-card tz-rows">
          <Row label="Счет" value={iban(account)} />
          <Row label="Вид счета" value={accountTitle(known)} />
          <Row label="Наименование клиента" value={c.name} />
          <Row label="УНП" value={c.unp} />
          <Row label="БИК банка" value={c.branch?.bic} />
          <Row label="Наименование банка" value={c.branch?.nameBic} />
          <Row label="Юридический адрес" value={[c.lawAddress?.zip, c.lawAddress?.region, (c.lawAddress?.address ?? "").trim()].filter(Boolean).join(", ")} />
        </div>
      )}
    </Page>
  );
}

export function Statement() {
  const tz = useTz();
  const { account = "" } = useParams();
  const [onlyToday, setOnlyToday] = useState(false);
  const [byDay, setByDay] = useState(true);
  // период из окна помощника: ?from=ГГГГ-ММ-ДД&to=ГГГГ-ММ-ДД
  const [query] = useSearchParams();
  const [from, setFrom] = useState(query.get("from") ?? "");
  const [to, setTo] = useState(query.get("to") ?? "");
  const [filters, setFilters] = useState(false);
  const todayIso = new Date().toISOString().slice(0, 10);
  const all = operationsOf(tz.docs, account, tz.incomes);
  const backwards = Boolean(from && to && from > to);
  const rows = all.filter((d) => {
    const day = isoDay(attr(d, A.executed) || attr(d, A.date));
    if (onlyToday) return day === todayIso;
    if (backwards) return false;
    return (!from || day >= from) && (!to || day <= to);
  });
  const setPeriod = (which: "from" | "to", value: string) => {
    setOnlyToday(false); // выбран период — «Сегодня» больше не действует
    (which === "from" ? setFrom : setTo)(value);
  };
  const groups = new Map<string, Doc[]>();
  for (const d of rows) groups.set(byDay ? attr(d, A.date) : "", [...(groups.get(byDay ? attr(d, A.date) : "") ?? []), d]);
  const paid = rows.filter((d) => !tz.incomes.includes(d));
  const come = rows.filter((d) => tz.incomes.includes(d));
  const sum = fromCents(paid.reduce((acc, d) => acc + cents(attr(d, A.amount)), 0));
  const sumIn = fromCents(come.reduce((acc, d) => acc + cents(attr(d, A.amount)), 0));
  const reset = () => {
    setOnlyToday(false);
    setFrom("");
    setTo("");
  };
  return (
    <Page
      title="Выписка по счету"
      subtitle={iban(account)}
      back="/tz"
      right={
        <button type="button" className="tz-top__btn" onClick={() => setFilters(true)} aria-label="Фильтры">
          <Icon name="filter" />
        </button>
      }
      footer={
        <button type="button" className="tz-primary" onClick={() => window.print()} disabled={rows.length === 0}>
          Печатная форма
        </button>
      }
    >
      <div className="tz-chips">
        <button
          type="button"
          className={onlyToday ? "is-on" : ""}
          onClick={() => {
            setOnlyToday((v) => !v);
            setFrom("");
            setTo("");
          }}
        >
          Сегодня
        </button>
        <button type="button" className={byDay ? "is-on" : ""} onClick={() => setByDay((v) => !v)}>
          Выписка за каждый день
        </button>
      </div>
      {backwards ? (
        <p className="tz-field__error" role="alert">
          Дата «с» позже даты «по»: поменяйте их местами в фильтрах.
        </p>
      ) : null}
      {tz.state === "loading" ? (
        <Skeleton rows={3} />
      ) : rows.length === 0 ? (
        <div className="tz-card">
          <Empty
            title="По данным фильтрам операции не найдены"
            action={
              <button type="button" className="tz-link" onClick={reset}>
                Сбросить фильтры
              </button>
            }
          />
        </div>
      ) : (
        <>
          <p className="tz-total">
            Списаний: {paid.length} на {money(sum)} BYN. {come.length > 0 ? `Поступлений: ${come.length} на ${money(sumIn)} BYN.` : "Поступлений в данных банка нет."}
          </p>
          {/* вход к помощнику из раздела (запись 02.12 07:40, В) */}
          <button
            type="button"
            className="tz-plaque tz-plaque--ai tz-ask-here"
            onClick={() => tz.openChat(from && to ? `Сколько я потратил с ${from.split("-").reverse().join(".")} по ${to.split("-").reverse().join(".")}` : "Сколько я потратил в этом месяце?")}
          >
            <Icon name="spark" size={18} />
            <span>
              Объяснить траты
              <em>Куда ушли деньги — по получателям и назначению</em>
            </span>
          </button>
          {[...groups.entries()].map(([day, items]) => (
            <section key={day || "all"} className="tz-daygroup">
              {day ? <h3 className="tz-day">{day}</h3> : null}
              <div className="tz-card tz-oplist">
                {items.map((d) => (
                  <OperationRow key={d.id} doc={d} />
                ))}
              </div>
            </section>
          ))}
        </>
      )}
      {filters ? (
        <Sheet
          title="Фильтры"
          onClose={() => setFilters(false)}
          action={
            <button type="button" className="tz-link" onClick={reset}>
              Сбросить
            </button>
          }
        >
          <label className="tz-switch">
            <span>Выписка за каждый день</span>
            <input type="checkbox" checked={byDay} onChange={(e) => setByDay(e.target.checked)} />
            <i />
          </label>
          <label className="tz-date">
            <span>С даты</span>
            <input type="date" value={from} onChange={(e) => setPeriod("from", e.target.value)} aria-invalid={backwards || undefined} />
          </label>
          <label className="tz-date">
            <span>По дату</span>
            <input type="date" value={to} onChange={(e) => setPeriod("to", e.target.value)} aria-invalid={backwards || undefined} />
          </label>
          {backwards ? (
            <p className="tz-field__error" role="alert">
              Дата «с» позже даты «по»: поменяйте их местами.
            </p>
          ) : null}
          <button type="button" className="tz-primary" disabled={backwards} onClick={() => setFilters(false)}>
            Применить
          </button>
        </Sheet>
      ) : null}
    </Page>
  );
}

export function AccountSettings() {
  const tz = useTz();
  const navigate = useNavigate();
  const [hidden, setHidden] = useState<string[]>(tz.prefs.hidden);
  const [totalFirst, setTotalFirst] = useState(tz.prefs.totalFirst);
  const [order, setOrder] = useState<string[]>(() => {
    const saved = tz.prefs.order;
    return tz.accounts.map((a) => a.number).sort((x, y) => (saved.indexOf(x) + 1 || 999) - (saved.indexOf(y) + 1 || 999));
  });
  useEffect(() => {
    setOrder((prev) => [...prev.filter((n) => tz.accounts.some((a) => a.number === n)), ...tz.accounts.map((a) => a.number).filter((n) => !prev.includes(n))]);
  }, [tz.accounts]);
  const move = (number: string, step: number) => {
    setOrder((prev) => {
      const i = prev.indexOf(number);
      const j = i + step;
      if (i < 0 || j < 0 || j >= prev.length) return prev;
      const next = [...prev];
      [next[i], next[j]] = [next[j], next[i]];
      return next;
    });
  };
  const save = () => {
    tz.savePrefs({ hidden, order, totalFirst });
    tz.toast("Настройка счетов сохранена");
    navigate("/tz");
  };
  return (
    <Page
      title="Настройка счетов"
      back="/tz"
      footer={
        <button type="button" className="tz-primary" onClick={save}>
          Сохранить
        </button>
      }
    >
      <div className="tz-card">
        <label className="tz-switch">
          <span>
            <strong>Остаток на всех счетах</strong>
            <small>Отображать первым на главном экране</small>
          </span>
          <input type="checkbox" checked={totalFirst} onChange={(e) => setTotalFirst(e.target.checked)} />
          <i />
        </label>
      </div>
      {order.length === 0 ? (
        <div className="tz-card">
          <Empty title="Счетов нет" text="В данных банка у этой организации нет открытых счетов." />
        </div>
      ) : (
        <div className="tz-card tz-setlist">
          {order.map((number, i) => {
            const acc = tz.accounts.find((a) => a.number === number);
            if (!acc) return null;
            const off = hidden.includes(number);
            const b = balanceText(tz.balances[number]);
            return (
              <div key={number} className={`tz-setrow${off ? " is-off" : ""}`}>
                <button
                  type="button"
                  className="tz-iconbtn"
                  aria-pressed={!off}
                  aria-label={off ? `Показать счёт ${number}` : `Скрыть счёт ${number}`}
                  onClick={() => setHidden((prev) => (off ? prev.filter((n) => n !== number) : [...prev, number]))}
                >
                  <Icon name={off ? "eyeOff" : "eye"} />
                </button>
                <div className="tz-setrow__main">
                  <strong>
                    {b.text} <small>{b.unit}</small>
                  </strong>
                  <span>{accountTitle(acc)}</span>
                  <small>{iban(number)}</small>
                </div>
                <div className="tz-setrow__move">
                  <button type="button" className="tz-iconbtn" disabled={i === 0} onClick={() => move(number, -1)} aria-label={`Поднять счёт ${number}`}>
                    <Icon name="up" size={18} />
                  </button>
                  <button type="button" className="tz-iconbtn tz-flip" disabled={i === order.length - 1} onClick={() => move(number, 1)} aria-label={`Опустить счёт ${number}`}>
                    <Icon name="up" size={18} />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Page>
  );
}
