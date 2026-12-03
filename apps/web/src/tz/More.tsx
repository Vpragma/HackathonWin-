// «Продукты и сервисы» и «Инфо» оболочки банка из ТЗ (кадры 052–084); во вкладке «Ещё» — вместе (запись 02.12 09:40). Живое: профиль организации, журнал действий,
// реквизиты банка, «О приложении». Остальное — плитка на месте, по нажатию «В прототипе не подключено».
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";

import { type Action, bank, BankError, type CreditOffer } from "./api";
import { shortName } from "./Home";
import { BRAND, BRAND_NOTE, useTz } from "./TzApp";
import { LoadingList, Empty, Icon, money, Page, Row, Skeleton } from "./ui";

const FINANCE = ["Депозиты", "Кредиты", "Карты", "Заявка на продукт"];
const SERVICE = ["Новый счет", "Пакеты услуг", "Выдача справки"];
const BUSINESS: [string, string, string][] = [
  ["Кредитные возможности", "Узнайте доступный кредитный лимит", "coins"],
  ["Проверка контрагента", "Проверяйте, а не рискуйте", "search"],
  ["Зарплатный проект", "Зачисляйте зарплату на выгодных условиях", "person"],
  ["Торговый и интернет-эквайринг", "Решение для приема платежей", "card"],
];

export function Products() {
  return (
    <div className="tz-products">
      <header className="tz-top tz-top--flat tz-top--solo">
        <div className="tz-top__title">
          <h1>Продукты и сервисы</h1>
        </div>
      </header>
      <ProductsBody />
    </div>
  );
}

/** Плитки продуктов — и на своём экране, и внутри «Ещё» (запись 02.12 09:40: меню симметрично, всё — в два нажатия). */
function ProductsBody() {
  const tz = useTz();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const off = (title: string) =>
    /кредит/i.test(title) ? navigate("/tz/credits", { state: { back: pathname } }) : tz.stub(`«${title}» в прототипе не подключено: в API банка этого раздела нет.`);
  const live = (title: string) => /кредит/i.test(title);
  return (
    <>
      <section className="tz-card">
        <h2 className="tz-cap">Финансы</h2>
        <div className="tz-grid tz-grid--2">
          {FINANCE.map((title, i) => (
            <button key={title} type="button" className={`tz-prod tz-prod--${i % 4}`} onClick={() => off(title)}>
              {title}
              {live(title) ? null : <em className="tz-stubmark">нет в прототипе</em>}
            </button>
          ))}
        </div>
      </section>
      <section className="tz-card">
        <h2 className="tz-cap">Обслуживание</h2>
        <div className="tz-grid tz-grid--3">
          {SERVICE.map((title, i) => (
            <button key={title} type="button" className={`tz-prod tz-prod--${(i + 1) % 4}`} onClick={() => off(title)}>
              {title}
              <em className="tz-stubmark">нет в прототипе</em>
            </button>
          ))}
        </div>
      </section>
      <h2 className="tz-cap tz-cap--out">Сервисы для бизнеса</h2>
      {BUSINESS.map(([title, note, icon]) => (
        <button key={title} type="button" className="tz-card tz-service" onClick={() => off(title)}>
          <span className="tz-service__art">
            <Icon name={icon} size={26} />
          </span>
          <span>
            <strong>{title}</strong>
            <small>{note}</small>
            {live(title) ? null : <em className="tz-stubmark">нет в прототипе</em>}
          </span>
        </button>
      ))}
    </>
  );
}

/** Кредиты банка: три предложения, чем больше сумма — тем ниже ставка; оформление — через помощника (подпись — человек). */
export function Credits() {
  const tz = useTz();
  const location = useLocation();
  const [rows, setRows] = useState<CreditOffer[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const stop = new AbortController();
    bank
      .creditOffers(tz.session, stop.signal)
      .then((all) => setRows(all.filter((o) => o.kind === "credit").sort((a, b) => Number(a.min_amount ?? 0) - Number(b.min_amount ?? 0))))
      .catch((err: unknown) => !stop.signal.aborted && setError(err instanceof BankError ? err.message : "Предложения не получены."));
    return () => stop.abort();
  }, [tz.session]);
  return (
    <Page title="Кредиты" back={(location.state as { back?: string } | null)?.back ?? "/tz/products"}>
      <LoadingList loading={!error && rows === null}>
        {error ? (
          <div className="tz-card">
            <Empty art="error" title="Предложения не получены" text={error} />
          </div>
        ) : !rows?.length ? (
          <div className="tz-card">
            <Empty title="Предложений нет" text="Банк сейчас не предлагает кредитов этой организации." />
          </div>
        ) : (
          <>
            <p className="tz-credit__lead">Чем больше сумма кредита, тем ниже ставка.</p>
            {rows.map((o) => (
              <section key={o.id} className="tz-card tz-credit">
                <header>
                  <strong>{o.title}</strong>
                  <span className="tz-credit__rate">{o.rate_percent.replace(".", ",")} %</span>
                </header>
                <p className="tz-credit__sum">
                  от {money(o.min_amount ?? "0")} до {money(o.limit)} {o.currency}
                  {o.term_months ? ` · до ${o.term_months} мес.` : ""}
                </p>
                <small>{o.conditions}</small>
                <button
                  type="button"
                  className="tz-link tz-left"
                  onClick={() => tz.openChat(`Хочу оформить ${o.title.replace(/^Кредит\s+/u, "кредит ")}`, { path: "/tz/credits", clientId: tz.session.clientId, state: location.state })}
                >
                  Оформить через помощника
                </button>
              </section>
            ))}
          </>
        )}
      </LoadingList>
    </Page>
  );
}

type Link = [title: string, icon: string, to: string | null, note?: string];

export function Info() {
  const tz = useTz();
  const navigate = useNavigate();
  const name = tz.client ? shortName(tz.client.name, tz.client) : tz.session.name;
  const groups: [string, Link[]][] = [
    [
      "Управление",
      [
        ["Статистика", "statement", "/tz/stats"],
        ["Профиль организации", "person", "/tz/profile"],
        ["Журнал действий", "book", "/tz/actions"],
        ["Как защищены данные", "shield", "/tz/privacy"],
      ],
    ],
    [
      "Для проверки",
      [
        ["Проверка по ТЗ", "check", "/tz/check"],
        ["Сбои банка", "bolt", "/tz/faults"],
      ],
    ],
    [
      "Обратная связь",
      [
        ["Написать в чат", "chat", "chat"],
        ["Переписка с банком", "mail", null],
        ["Шаблоны писем", "docs", null],
        ["Оценить приложение", "star", null],
        ["Контакты", "phone", null],
      ],
    ],
    [
      "Банк",
      [
        ["Курсы валют", "coins", null, "Курсов валют в API банка нет."],
        ["Отделения на карте", "pin", null],
        ["Новости", "docs", null],
        ["Реквизиты банка", "statement", "/tz/bank"],
        ["Банковский день", "clock", "/tz/bank-day"],
        ["О приложении", "info", "/tz/about"],
      ],
    ],
  ];
  const open = ([title, , to, note]: Link) => {
    if (to === "chat") tz.openChat();
    else if (to) navigate(to);
    else tz.stub(note ?? `«${title}» в прототипе не подключено.`);
  };
  return (
    <div className="tz-info">
      <header className="tz-home__head">
        <div className="tz-org tz-org--static">
          <span className="tz-avatar" aria-hidden="true">
            <i />
          </span>
          <strong>{name}</strong>
        </div>
        <button type="button" className="tz-round" onClick={tz.logout} aria-label="Выйти и выбрать другую организацию">
          <Icon name="exit" size={20} />
        </button>
      </header>
      <button type="button" className="tz-banner" onClick={() => navigate("/tz/check")}>
        <strong>Проверка по ТЗ</strong>
        <span>Все сценарии оценки — по одной фразе на каждый</span>
      </button>
      {groups.map(([title, links], i) => (
        <div key={title}>
          <section className="tz-card tz-menu">
            <h2 className="tz-cap">{title}</h2>
            {links.map((link) => (
              <button key={link[0]} type="button" onClick={() => open(link)}>
                <Icon name={link[1]} />
                <span>{link[0]}</span>
              </button>
            ))}
          </section>
          {i === 1 ? (
            // «Ещё» (запись 02.12 09:40): продукты и сервисы — здесь же, не дальше двух нажатий
            <section className="tz-more__products" aria-label="Продукты и сервисы">
              <h2 className="tz-cap tz-cap--out">Продукты и сервисы</h2>
              <ProductsBody />
            </section>
          ) : null}
        </div>
      ))}
      <p className="tz-muted tz-center">{BRAND_NOTE}</p>
    </div>
  );
}

export function Profile() {
  const tz = useTz();
  const c = tz.client;
  return (
    <Page title="Профиль организации" back="/tz/info">
      {!c ? (
        <Skeleton rows={1} />
      ) : (
        <>
          <div className="tz-card tz-profile">
            <span className="tz-avatar tz-avatar--big" aria-hidden="true">
              <i />
            </span>
            <h2>{c.name}</h2>
          </div>
          <div className="tz-card tz-rows">
            <Row label="Номер клиента в банке" value={String(c.id)} />
            <Row label="УНП организации" value={c.unp} />
            <Row label="Форма" value={c.type?.description} />
            <Row label="Адрес" value={[c.lawAddress?.zip, c.lawAddress?.country, c.lawAddress?.region, (c.lawAddress?.address ?? "").trim()].filter(Boolean).join(", ")} />
            <Row label="Обслуживающее подразделение" value={c.branch?.id ? `Отделение № ${c.branch.id}` : ""} />
            <Row label="Руководитель" value={c.contacts?.chiefName} />
            <Row label="Телефон" value={c.contacts?.chiefPhone ? `+${c.contacts.chiefPhone}` : ""} />
            <Row label="Счетов" value={String(c.accounts.length)} />
          </div>
        </>
      )}
    </Page>
  );
}

const ROUTES: [RegExp, string][] = [
  [/\/documents\/\d+\/sign$/, "Подписание и отправка документа"],
  [/\/documents\/\d+$/, "Заполнение документа"],
  [/\/documents$/, "Документы"],
  [/\/counterparties$/, "Справочник контрагентов"],
  [/\/balance$/, "Остаток по счёту"],
  [/\/clients\/\d+$/, "Сведения о клиенте"],
];

function actionTitle(a: Action): string {
  const found = ROUTES.find(([rx]) => rx.test(a.path));
  const what = found ? found[1] : a.path;
  return a.method === "POST" && what === "Документы" ? "Создание документа" : what;
}

/** Журнал действий: каждый запрос к API банка от имени организации — время, что делали, код ответа, X-Request-ID. */
const EVENT_TITLE: Record<string, string> = {
  CONFIRMATION_REQUESTED: "Черновик показан на подтверждение",
  CONFIRMED: "Человек подтвердил реквизиты",
  DECLINED: "Человек отказался — ничего не создано и не отправлено",
  NO_RESPONSE: "Нет ответа больше 15 минут — черновик не отправлен",
  SIGNED: "Подпись принята: код верный",
};

export function ActionLog() {
  const tz = useTz();
  const [rows, setRows] = useState<Action[] | null>(null);
  const [error, setError] = useState("");
  const load = () => {
    setError("");
    setRows(null);
    bank
      .actions(tz.session)
      .then(setRows)
      .catch((err: unknown) => setError(err instanceof BankError ? err.message : "Журнал не получен."));
  };
  const location = useLocation();
  useEffect(load, [tz.session]);
  const download = () => {
    const blob = new Blob([JSON.stringify(rows ?? [], null, 1)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `journal-${tz.session.clientId}.json`;
    link.click();
    URL.revokeObjectURL(link.href);
  };
  return (
    <Page
      title="Журнал действий"
      back={(location.state as { back?: string } | null)?.back ?? "/tz/info"}
      right={
        <button type="button" className="tz-top__btn" onClick={load} aria-label="Обновить журнал">
          <Icon name="repeat" />
        </button>
      }
      footer={
        <button type="button" className="tz-primary" onClick={download} disabled={!rows || rows.length === 0}>
          Выгрузить в JSON
        </button>
      }
    >
      <LoadingList loading={!error && rows === null}>
        {error ? (
          <div className="tz-card">
            <Empty
              art="error"
              title="Журнал не получен"
              text={error}
              action={
                <button type="button" className="tz-link" onClick={load}>
                  Обновить
                </button>
              }
            />
          </div>
        ) : !rows?.length ? (
          <div className="tz-card">
            <Empty title="Записей нет" text="Здесь появятся запросы к банку от имени организации — ваши и помощника." />
          </div>
        ) : (
          rows.map((a, i) =>
            a.kind === "event" ? (
              <div key={`ev${i}`} className="tz-card tz-log tz-log--event">
                <span className="tz-log__code tz-log__code--event">Событие</span>
                <div>
                  <strong>
                    {a.at.slice(11, 19)}
                    <em className="tz-log__who">{a.actor === "assistant" ? "Помощник" : a.actor === "system" ? "Банк" : "Вы"}</em>
                  </strong>
                  <span>{EVENT_TITLE[a.event ?? "CONFIRMED"]}</span>
                  <small>
                    {[a.documentId ? `№ ${a.documentId}` : "", a.amount ? `${money(a.amount)} BYN` : "", a.payee ?? ""].filter(Boolean).join(" · ") || "—"}
                  </small>
                  <small>
                    {a.event} {a.requestId ? `· X-Request-ID ${a.requestId}` : ""}
                    {a.hash ? ` · отпечаток ${a.hash.slice(0, 12)}…` : ""}
                  </small>
                </div>
              </div>
            ) : (
            <div key={a.requestId + i} className="tz-card tz-log">
              <span className={`tz-log__code${a.status >= 400 ? " is-bad" : ""}`}>{a.status}</span>
              <div>
                <strong>
                  {a.at.slice(11, 19)}
                  {a.actor === "assistant" ? <em className="tz-log__who">Помощник</em> : null}
                </strong>
                <span>{actionTitle(a)}</span>
                <small>
                  {a.method} {a.path.replace(/^\/api\/v1/, "")} · {a.ms} мс
                </small>
                <small>X-Request-ID {a.requestId}</small>
              </div>
            </div>
            ),
          )
        )}
      </LoadingList>
    </Page>
  );
}

export function BankRequisites() {
  const tz = useTz();
  const b = tz.client?.branch;
  return (
    <Page title="Реквизиты банка" back="/tz/info">
      {!tz.client ? (
        <Skeleton rows={1} />
      ) : (
        <div className="tz-card tz-rows">
          <Row label="Наименование" value={b?.nameBic} />
          <Row label="БИК" value={b?.bic} />
          <Row label="Отделение" value={b?.id ? `№ ${b.id}` : ""} />
        </div>
      )}
      <p className="tz-muted tz-note">Реквизиты — из сведений о клиенте в API банка. Других реквизитов банка API не отдаёт.</p>
    </Page>
  );
}

export function BankDay() {
  return (
    <Page title="Банковский день" back="/tz/info">
      <div className="tz-card tz-rows">
        <Row label="Приём документов" value="Круглосуточно (учебный стенд)" />
        <Row label="Исполнение" value="Не мгновенное: статус «В обработке» сменится на «Исполнен»" />
        <Row label="Подтверждение" value="Одноразовый код из сообщения банка" />
      </div>
      <p className="tz-muted tz-note">Расписания банковского дня в API банка нет: здесь — правила учебного стенда.</p>
    </Page>
  );
}

export function About() {
  return (
    <Page title="О приложении" back="/tz/info">
      <div className="tz-card tz-profile">
        <span className="tz-mark" aria-hidden="true">
          <i />
        </span>
        <h2>{BRAND}</h2>
        <p>{BRAND_NOTE}</p>
      </div>
      <div className="tz-card tz-rows">
        <Row label="Что это" value="Оболочка интернет-банка для бизнеса с помощником: готовит операции, подписывает человек" />
        <Row label="Данные" value="Учебные клиенты, счета и платежи из задания хакатона" />
        <Row label="Банк" value="Имитация API из задания: клиент, остаток, контрагенты, документы, создание, заполнение, подпись" />
        <Row label="Версия" value="Прототип, декабрь 2026" />
      </div>
    </Page>
  );
}
