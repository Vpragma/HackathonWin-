// «Статусы документов» оболочки банка из ТЗ: вкладки, список по датам, карточка документа, подпись кодом
// (кадры 016–027). Статусы и признак «избранное» — из API ТЗ; удалённых документов в API нет — вкладка пустая.
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";

import { A, attr, bank, BankError, type BankRequest, definite, type Doc, statusKind, type StatusKind, uuid } from "./api";
import { useTz } from "./TzApp";
import { AskInput, LoadingList, Dialog, Empty, iban, Icon, isoDay, money, Page, Row, Sheet, Skeleton } from "./ui";

type Tab = "all" | "executed" | "sign" | "signed" | "processing" | "rejected" | "drafts" | "favorites" | "deleted";
const TABS: [Tab, string][] = [
  ["all", "Все"],
  ["executed", "Исполненные"],
  ["sign", "На подпись"],
  ["signed", "Подписанные"],
  ["processing", "В обработке"],
  ["rejected", "Отказанные"],
  ["drafts", "Черновики"],
  ["favorites", "Избранные"],
  ["deleted", "Удаленные"],
];
const BY_TAB: Partial<Record<Tab, StatusKind>> = { executed: "executed", sign: "ready", signed: "second", processing: "accepted", rejected: "rejected", drafts: "draft" };
export const STATUS_TITLE: Record<StatusKind, string> = {
  draft: "Черновик",
  ready: "На подписи",
  second: "Ожидает вторую подпись",
  accepted: "В обработке",
  executed: "Исполнен",
  rejected: "Отклонен",
};
export const DOC_TITLE = "ПЛАТЕЖНОЕ ПОРУЧЕНИЕ (BYN) ВНУТРИ РБ";

export function StatusLine({ doc }: { doc: Doc }) {
  const kind = statusKind(doc);
  return (
    <span className={`tz-status tz-status--${kind}`}>
      <i />
      {STATUS_TITLE[kind]}
    </span>
  );
}

export function Documents() {
  const tz = useTz();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = (TABS.some(([key]) => key === params.get("tab")) ? params.get("tab") : "all") as Tab;
  const [filters, setFilters] = useState(false);
  const [query, setQuery] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);

  // «Показать в документах» из ответа помощника: только найденные им документы
  const ids = useMemo(() => (params.get("ids") ?? "").split(",").map(Number).filter((n) => n > 0), [params]);
  const setTab = (next: Tab) => setParams(next === "all" ? {} : { tab: next }, { replace: true });
  const fresh = Number(params.get("new") ?? 0); // только что сохранённый документ: подсвечен в списке
  const tabs = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // выбранная вкладка — на виду: двигаем только строку вкладок, не страницу
    const row = tabs.current;
    const on = row?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (row && on) row.scrollLeft = on.offsetLeft - row.offsetLeft - (row.clientWidth - on.clientWidth) / 2;
  }, [tab]);
  useEffect(() => {
    if (fresh && tz.state === "ready") document.querySelector(".tz-doc.is-new")?.scrollIntoView({ block: "center" });
  }, [fresh, tz.state]);
  const filtered = Boolean(query || from || to);
  const rows = useMemo(() => {
    const word = query.trim().toLowerCase();
    return tz.docs
      .filter((d) => {
        if (tab === "deleted") return false;
        if (ids.length > 0 && !ids.includes(d.id)) return false;
        if (tab === "favorites" && !d.isFavorite) return false;
        if (BY_TAB[tab] && statusKind(d) !== BY_TAB[tab]) return false;
        const day = isoDay(attr(d, A.date));
        if ((from && day < from) || (to && day > to)) return false;
        return !word || `${attr(d, A.payee)} ${attr(d, A.purpose)} ${d.id} ${attr(d, A.number)}`.toLowerCase().includes(word);
      })
      .sort((x, y) => (isoDay(attr(y, A.date)) + String(y.id)).localeCompare(isoDay(attr(x, A.date)) + String(x.id)));
  }, [tz.docs, tab, query, from, to, ids]);
  const groups = useMemo(() => {
    const map = new Map<string, Doc[]>();
    for (const d of rows) map.set(attr(d, A.date) || "Без даты", [...(map.get(attr(d, A.date) || "Без даты") ?? []), d]);
    return [...map.entries()];
  }, [rows]);
  const reset = () => {
    setQuery("");
    setFrom("");
    setTo("");
  };
  const markPicked = async () => {
    setBusy(true);
    try {
      for (const id of picked) await bank.fill(tz.session, id, {}, true);
      tz.toast(`В избранное добавлено: ${picked.length}`);
      setPicked([]);
      setPicking(false);
      await tz.reload();
    } catch (err) {
      tz.toast(err instanceof BankError ? err.message : "Не получилось изменить избранное");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="tz-docs">
      <header className="tz-top tz-top--flat">
        {/* сверху слева — статистика (запись человека 02.12 13:55, п. 1); выделение — в меню справа */}
        <button type="button" className="tz-top__btn tz-docs__stats" onClick={() => navigate("/tz/stats")} aria-label="Статистика">
          <Icon name="chart" size={28} />
        </button>
        <div className="tz-top__title">
          <h1>Статусы документов</h1>
        </div>
        <div className="tz-top__right">
          <button
            type="button"
            className={`tz-top__btn${picking ? " is-on" : ""}`}
            aria-pressed={picking}
            aria-label="Выбрать несколько документов"
            onClick={() => {
              setPicking((v) => !v);
              setPicked([]);
            }}
          >
            <Icon name="select" />
          </button>
          <button type="button" className={`tz-top__btn${filtered ? " is-on" : ""}`} onClick={() => setFilters(true)} aria-label="Фильтры">
            <Icon name="filter" />
          </button>
        </div>
      </header>
      <div ref={tabs} className="tz-chips tz-chips--scroll" role="tablist" aria-label="Статусы документов">
        {TABS.map(([key, title]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "is-on" : ""} onClick={() => setTab(key)}>
            {title}
          </button>
        ))}
      </div>
      {/* строка поиска с помощником (запись 02.12 07:40, В): «найди платёж Бете за ноябрь», «где мой платёж» */}
      <AskInput className="tz-ask-here" icon="search" placeholder="Найти с помощником: «платёж Бете за ноябрь»" onSend={tz.openChat} />
      {ids.length > 0 ? (
        <div className="tz-found" role="status">
          <span>Нашёл помощник: {ids.length}</span>
          <button type="button" className="tz-link" onClick={() => setParams({}, { replace: true })}>
            Показать все
          </button>
        </div>
      ) : null}
      {tab === "all" || tab === "processing" || tab === "sign" ? <Requests only={tab === "all" ? null : tab} /> : null}
      <LoadingList loading={tz.state === "loading"}>
        {tz.state === "error" ? (
          <div className="tz-card tz-gap">
            <Empty
              art="error"
              title="Произошла ошибка при получении документов"
              text={tz.error}
              action={
                <button type="button" className="tz-link" onClick={() => void tz.reload()}>
                  Обновить
                </button>
              }
            />
          </div>
        ) : rows.length === 0 ? (
          <div className="tz-card tz-gap">
            <Empty
              art={tab === "favorites" ? "star" : "folder"}
              title="Документы не найдены"
              text={tab === "deleted" ? "Удалённых документов API банка не отдаёт." : "Измените параметры поиска."}
              action={
                filtered ? (
                  <button type="button" className="tz-link" onClick={reset}>
                    Сбросить фильтры
                  </button>
                ) : undefined
              }
            />
          </div>
        ) : (
          groups.map(([day, items]) => (
            <section key={day} className="tz-daygroup">
              <h3 className="tz-day">{day}</h3>
              {items.map((d) => {
                const on = picked.includes(d.id);
                return (
                  <button
                    key={d.id}
                    type="button"
                    className={`tz-card tz-doc${on ? " is-picked" : ""}${d.id === fresh ? " is-new" : ""}`}
                    onClick={() => (picking ? setPicked((prev) => (on ? prev.filter((x) => x !== d.id) : [...prev, d.id])) : navigate(`/tz/documents/${d.id}`))}
                  >
                    <span className="tz-doc__top">
                      <StatusLine doc={d} />
                      {d.isFavorite ? <Icon name="star" size={16} /> : null}
                      {picking ? <span className={`tz-check${on ? " is-on" : ""}`} aria-hidden="true" /> : null}
                    </span>
                    <strong className="tz-doc__sum">
                      {attr(d, A.amount) ? money(attr(d, A.amount)) : "0,00"} <small>BYN</small>
                    </strong>
                    <span className="tz-doc__kind">{DOC_TITLE}</span>
                    <span className="tz-doc__payee">{attr(d, A.payee)}</span>
                    <span className="tz-doc__purpose">{attr(d, A.purpose)}</span>
                  </button>
                );
              })}
            </section>
          ))
        )}
      </LoadingList>
      {picking ? (
        <div className="tz-pickbar">
          <span>Выбрано: {picked.length}</span>
          <button type="button" className="tz-primary" disabled={picked.length === 0 || busy} onClick={() => void markPicked()}>
            В избранное
          </button>
        </div>
      ) : (
        <button
          type="button"
          className={`tz-fab tz-fab--star${tab === "favorites" ? " is-on" : ""}`}
          aria-label="Избранные документы"
          onClick={() => setTab(tab === "favorites" ? "all" : "favorites")}
        >
          <Icon name="star" size={22} />
        </button>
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
          <label className="tz-date">
            <span>Получатель, назначение или номер</span>
            <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Например: Альфа" />
          </label>
          <label className="tz-date">
            <span>С даты</span>
            <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label className="tz-date">
            <span>По дату</span>
            <input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
          </label>
          <button type="button" className="tz-primary" onClick={() => setFilters(false)}>
            Применить
          </button>
        </Sheet>
      ) : null}
    </div>
  );
}

/** Подпись документа одноразовым кодом: банк шлёт код на «телефон» клиента, человек вводит его сам. */
export function SignSheet({ doc, onClose, onDone }: { doc: Doc; onClose: () => void; onDone: (signed: Doc) => void }) {
  const tz = useTz();
  const [code, setCode] = useState("");
  const [sms, setSms] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const sent = useRef({ code: "", key: "" });

  const request = async () => {
    setBusy(true);
    setError("");
    setCode("");
    try {
      await bank.otp(tz.session, doc.id);
      const box = await bank.phone(tz.session);
      setSms(box.filter((m) => m.documentId === doc.id).at(-1)?.text ?? "");
    } catch (err) {
      setError(err instanceof BankError ? err.message : "Банк не выдал код подтверждения.");
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    void request();
    // код запрашивается один раз при открытии листа
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doc.id]);

  const sign = async () => {
    setBusy(true);
    setError("");
    try {
      // ключ повтора — один на этот документ и код: ответ потерялся — повтор вернёт тот же результат
      const mine = code.trim();
      if (sent.current.code !== mine) sent.current = { code: mine, key: uuid() };
      onDone(await bank.sign(tz.session, doc.id, mine, sent.current.key));
    } catch (err) {
      if (definite(err)) sent.current = { code: "", key: "" };
      setError(err instanceof BankError ? err.message : "Подписать не получилось.");
      setBusy(false);
    }
  };
  return (
    <Sheet title="Подтверждение кодом" onClose={onClose}>
      <p className="tz-sign__what">
        {DOC_TITLE}: {money(attr(doc, A.amount))} BYN, получатель — {attr(doc, A.payee)}
      </p>
      {sms ? (
        <div className="tz-sms" aria-label="Сообщение банка на учебный телефон">
          <Icon name="phone" size={18} />
          <p>
            <small>Учебный телефон клиента · сообщение банка</small>
            {sms}
          </p>
        </div>
      ) : null}
      <label className="tz-date">
        <span>Код из сообщения банка</span>
        <input
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={6}
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
          placeholder="6 цифр"
          aria-invalid={error ? true : undefined}
        />
      </label>
      {error ? (
        <p className="tz-field__error" role="alert">
          {error}
        </p>
      ) : null}
      <p className="tz-sign__hint">Код подтверждает именно этот документ: если изменить в нём любое поле, код перестанет действовать.</p>
      <button type="button" className="tz-primary" disabled={busy || code.length !== 6} onClick={() => void sign()}>
        Подписать и отправить
      </button>
      <button type="button" className="tz-link tz-center" disabled={busy} onClick={() => void request()}>
        Прислать код ещё раз
      </button>
    </Sheet>
  );
}

export function DocumentCard() {
  const tz = useTz();
  const navigate = useNavigate();
  const { id = "" } = useParams();
  const doc = tz.docs.find((d) => String(d.id) === id);
  const [signing, setSigning] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const moving = doc !== undefined && statusKind(doc) === "accepted"; // принят, но ещё не исполнен и не отклонён
  const refresh = useRef(tz.refresh);
  refresh.current = tz.refresh;
  useEffect(() => {
    if (!moving) return;
    let left = true;
    let timer = 0;
    let n = 0;
    const again = () => {
      timer = window.setTimeout(() => {
        n += 1;
        void refresh.current().finally(() => left && again());
      }, n < 20 ? 1500 : 10_000); // первые полминуты часто, дальше редко: проверки банка могут идти долго
    };
    again();
    return () => {
      left = false;
      window.clearTimeout(timer);
    };
  }, [moving]);

  if (tz.state === "loading") {
    return (
      <Page title="Документ" back="/tz/documents">
        <Skeleton rows={2} />
      </Page>
    );
  }
  if (!doc) {
    return (
      <Page title="Документ" back="/tz/documents">
        <div className="tz-card">
          <Empty title="Документ не найден" text={`Документа № ${id} среди документов организации нет.`} />
        </div>
      </Page>
    );
  }
  const kind = statusKind(doc);
  const editable = kind === "draft" || kind === "ready";
  /** Действие с документом. true — банк принял; отказ показан, экран остаётся на месте. */
  const act = async (work: () => Promise<unknown>, ok: string): Promise<boolean> => {
    setBusy(true);
    try {
      await work();
      tz.toast(ok);
      await tz.refresh();
      return true;
    } catch (err) {
      tz.toast(err instanceof BankError ? err.message : "Банк отклонил действие");
      return false;
    } finally {
      setBusy(false);
    }
  };
  // Тот же платёж сообщением ISO 20022 pain.001: файл собирает сервис помощника по документу банка, документ не меняется
  const downloadIso = async () => {
    setBusy(true);
    try {
      const res = await fetch(`/agent/api/v1/documents/${doc.id}/iso20022`, {
        headers: { Authorization: `Bearer ${tz.session.accessToken}`, "X-Bank": "tz" },
        credentials: "same-origin",
      });
      if (!res.ok) throw new Error(String(res.status));
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await res.blob());
      link.download = `pain001-${doc.id}.xml`;
      link.click();
      URL.revokeObjectURL(link.href);
      tz.toast("Файл pain.001 сохранён: учебная выгрузка ISO 20022");
    } catch {
      tz.toast("Выгрузить не получилось: в документе не хватает реквизитов или помощник не подключён");
    } finally {
      setBusy(false);
    }
  };
  const clear = { [A.amount]: null, [A.purpose]: null, [A.account]: null, [A.payee]: null, [A.payeeUnp]: null, [A.payeeAccount]: null, [A.payeeBank]: null, [A.payeeBic]: null };

  return (
    <Page
      title={`Документ № ${doc.id}`}
      back="/tz/documents"
      right={
        <button
          type="button"
          className={`tz-top__btn${doc.isFavorite ? " is-on" : ""}`}
          disabled={busy}
          aria-pressed={doc.isFavorite}
          aria-label={doc.isFavorite ? "Убрать из избранного" : "Добавить в избранное"}
          onClick={() => void act(() => bank.fill(tz.session, doc.id, {}, !doc.isFavorite), doc.isFavorite ? "Убрано из избранного" : "Добавлено в избранное")}
        >
          <Icon name="star" />
        </button>
      }
      footer={
        kind === "ready" ? (
          <button type="button" className="tz-primary" disabled={busy} onClick={() => setSigning(true)}>
            Подписать и отправить
          </button>
        ) : kind === "draft" ? (
          <button type="button" className="tz-primary" onClick={() => navigate(`/tz/create/payment?doc=${doc.id}`)}>
            Редактировать
          </button>
        ) : (
          <button type="button" className="tz-primary" onClick={() => navigate(`/tz/create/payment?from=${doc.id}`)}>
            Повторить платеж
          </button>
        )
      }
    >
      <div className="tz-card tz-doccard">
        <StatusLine doc={doc} />
        <p className="tz-doccard__sum">
          {attr(doc, A.amount) ? money(attr(doc, A.amount)) : "0,00"} <small>BYN</small>
        </p>
        <p className="tz-doc__kind">{DOC_TITLE}</p>
        {doc.status.businessDescription ? <p className="tz-doccard__note">{doc.status.businessDescription}</p> : null}
        {kind === "accepted" && !doc.status.businessDescription ? <p className="tz-doccard__note">Принят банком. Это ещё не исполнение: дальше проверки банка и расчёт, статус обновится на «Исполнен».</p> : null}
        {moving ? (
          <button type="button" className="tz-link tz-left" disabled={busy} onClick={() => void tz.refresh()}>
            Обновить
          </button>
        ) : null}
        {kind === "rejected" ? <p className="tz-doccard__note">Отказ с кодом причины: деньги не двигались.</p> : null}
      </div>
      <div className="tz-card tz-rows">
        <Row label="Получатель" value={attr(doc, A.payee)} />
        <Row label="УНП получателя" value={attr(doc, A.payeeUnp)} />
        <Row label="Счет получателя" value={iban(attr(doc, A.payeeAccount))} />
        <Row label="Банк получателя" value={[attr(doc, A.payeeBank), attr(doc, A.payeeBic)].filter(Boolean).join(", ")} />
        <Row label="Со счета" value={iban(attr(doc, A.account))} />
        <Row label="Назначение платежа" value={attr(doc, A.purpose)} />
        <Row label="№ и дата документа" value={[attr(doc, A.number), attr(doc, A.date)].filter(Boolean).join(" от ")} />
        <Row label="Очередность платежа" value={attr(doc, A.urgency)} />
        {attr(doc, A.received) ? <Row label="Принят банком" value={attr(doc, A.received)} /> : null}
        {attr(doc, A.executed) ? <Row label="Исполнен" value={attr(doc, A.executed)} /> : null}
        {attr(doc, A.reference) ? <Row label="Референс" value={attr(doc, A.reference)} /> : null}
      </div>
      <div className="tz-card tz-menu">
        {editable ? (
          <button type="button" onClick={() => navigate(`/tz/create/payment?doc=${doc.id}`)}>
            <Icon name="edit" />
            <span>Редактировать</span>
          </button>
        ) : null}
        <button type="button" onClick={() => tz.openChat(`Что с платежом № ${doc.id}?`)}>
          <Icon name="spark" />
          <span>Спросить помощника</span>
        </button>
        <button type="button" onClick={() => navigate(`/tz/create/payment?from=${doc.id}`)}>
          <Icon name="repeat" />
          <span>Создать такой же</span>
        </button>
        <button type="button" onClick={() => window.print()}>
          <Icon name="print" />
          <span>Печатная форма</span>
        </button>
        <button type="button" disabled={busy} onClick={() => void downloadIso()}>
          <Icon name="share" />
          <span>Скачать в ISO 20022</span>
        </button>
        {editable ? (
          <button type="button" className="is-danger" disabled={busy} onClick={() => setConfirmDelete(true)}>
            <Icon name="trash" />
            <span>Удалить черновик</span>
          </button>
        ) : (
          <button type="button" onClick={() => tz.stub("Отзыв документа в прототипе не подключён: в API банка такого запроса нет.")}>
            <Icon name="close" />
            <span>Отозвать</span>
          </button>
        )}
      </div>
      {signing ? (
        <SignSheet
          doc={doc}
          onClose={() => setSigning(false)}
          onDone={() => {
            setSigning(false);
            setDone(true);
            void tz.refresh();
          }}
        />
      ) : null}
      {done ? (
        <Dialog
          title="Документ принят банком"
          text="Это ещё не исполнение: дальше проверки банка и расчёт, статус обновится на «Исполнен»."
          onClose={() => setDone(false)}
        />
      ) : null}
      {confirmDelete ? (
        <Dialog
          title="Удалить черновик?"
          text={`Реквизиты документа № ${doc.id} будут очищены. Деньги не списываются.`}
          onClose={() => setConfirmDelete(false)}
          actions={
            <>
              <button type="button" className="tz-link" onClick={() => setConfirmDelete(false)}>
                Отмена
              </button>
              <button
                type="button"
                className="tz-link"
                onClick={() => {
                  setConfirmDelete(false);
                  void act(() => bank.fill(tz.session, doc.id, clear), "Черновик удалён").then((ok) => ok && navigate("/tz/documents?tab=drafts"));
                }}
              >
                Удалить
              </button>
            </>
          }
        />
      ) : null}
    </Page>
  );
}

const REQUEST_STATUS: Record<string, [string, string]> = {
  AWAITING_SIGNATURE: ["Ждёт отправки", "Отправьте её в банк из разговора с помощником — кодом из сообщения банка."],
  DRAFT: ["Черновик", "Заявка ещё не отправлена."],
  SIGNED: ["Отправлена в банк", "Банк рассматривает заявку."],
  ACCEPTED: ["Отправлена в банк — на рассмотрении", "Банк рассмотрит заявку и сообщит решение. Деньги поступят на счёт только после одобрения."],
  EXECUTED: ["Одобрена", "Банк одобрил заявку."],
  REJECTED: ["Отклонена банком", "Банк отказал по заявке."],
  CANCELLED: ["Отозвана", "Заявка отозвана — банк её не рассматривает."],
  EXPIRED: ["Истекла", "Заявка не была отправлена вовремя."],
};

/** Заявки в банк (кредит и другие) — отдельным блоком над документами: у них свой путь — отправить, рассмотрение, решение. */
function Requests({ only }: { only: "processing" | "sign" | null }) {
  const tz = useTz();
  const [rows, setRows] = useState<BankRequest[]>([]);
  useEffect(() => {
    const stop = new AbortController();
    bank
      .requests(tz.session, stop.signal)
      .then((all) => setRows(all.filter((r) => r.type === "request" && r.status !== "CANCELLED")))
      .catch(() => setRows([]));
    return () => stop.abort();
  }, [tz.session, tz.docs]);
  const shown = rows.filter((r) => (only === "sign" ? r.status === "AWAITING_SIGNATURE" : only === "processing" ? r.status === "ACCEPTED" || r.status === "SIGNED" : true));
  if (!shown.length) return null;
  return (
    <section className="tz-daygroup tz-requests">
      <h3 className="tz-day">Заявки в банк</h3>
      {shown.map((r) => {
        const [label, note] = REQUEST_STATUS[r.status] ?? [r.status, ""];
        return (
          <div key={r.id} className="tz-card tz-doc tz-request">
            <span className="tz-doc__top">
              <span className={`tz-request__status is-${r.status.toLowerCase()}`}>{label}</span>
            </span>
            <strong>{r.title || "Заявка"}</strong>
            <small>
              № {r.number} · {r.created_at.slice(0, 10).split("-").reverse().join(".")}
            </small>
            <small>{note}</small>
          </div>
        );
      })}
    </section>
  );
}
