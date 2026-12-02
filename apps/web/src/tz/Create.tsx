// «Платежи» и форма платёжного поручения (BYN) внутри РБ по шагам (кадры 028–051).
// Живой — один вид платежа: его документ создаётся, заполняется и подписывается запросами API ТЗ.
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { A, attr, bank, BankError, definite, type Doc, statusKind, uuid } from "./api";
import { SignSheet } from "./Documents";
import { accountTitle, cents, fromCents } from "./Home";
import { useTz } from "./TzApp";
import { Dialog, Field, iban, Icon, money, Page, Row, Segmented, Sheet, shortIban, today } from "./ui";

type Item = { title: string; note?: string; icon: string; live?: boolean };
const RUB: Item[][] = [
  [
    { title: "Внутри РБ", note: "Внутри РБ", icon: "briefcase", live: true },
    { title: "Между своими счетами", icon: "swap" },
    { title: "Мгновенный платеж", note: "24/7 с комиссией", icon: "bolt" },
    { title: "ЕРИП", note: "Оплата госпошлины", icon: "fast" },
  ],
  [{ title: "Зарплата", note: "Выплаты физическим лицам", icon: "coins" }],
  [{ title: "Перевод на карту", note: "Для владельцев корпоративных карт", icon: "card" }],
];
const FX: Item[][] = [
  [
    { title: "За пределы РБ", note: "В российских рублях", icon: "swap" },
    { title: "Внутри РБ", note: "В разных валютах", icon: "coins" },
  ],
  [{ title: "Сведения о валютных поступлениях", icon: "statement" }],
  [{ title: "Зарплата", note: "Выплаты физическим лицам", icon: "coins" }],
  [{ title: "Перевод на карту", note: "Для владельцев корпоративных карт", icon: "card" }],
];

export function CreateList() {
  const tz = useTz();
  const navigate = useNavigate();
  const [tab, setTab] = useState<"rub" | "fx">("rub");
  return (
    <div className="tz-create">
      <header className="tz-top tz-top--flat tz-top--solo">
        <div className="tz-top__title">
          <h1>Платежи</h1>
        </div>
      </header>
      <Segmented
        label="Вид платежей"
        value={tab}
        onChange={setTab}
        options={[
          ["rub", "Рублевые"],
          ["fx", "Валютные"],
        ]}
      />
      {tz.state === "ready" && tz.accounts.length === 0 ? (
        <div className="tz-card tz-note" role="note">
          <p>
            <strong>Платить не с чего:</strong> у организации нет счетов. Откройте счёт в банке — платежи появятся здесь.
          </p>
        </div>
      ) : null}
      {(tab === "rub" ? RUB : FX).map((group, i) => (
        <div key={i} className="tz-card tz-menu">
          {group.map((item) => (
            <button
              key={item.title}
              type="button"
              className={item.live ? "" : "is-stub"}
              onClick={() => (item.live && tz.accounts.length === 0 && tz.state === "ready" ? tz.stub("У организации нет счетов: платёж создать не с чего.") : item.live ? navigate("/tz/create/payment") : tz.stub(`«${item.title}» в прототипе не подключено: в API банка есть только платёжное поручение в белорусских рублях.`))}
            >
              <Icon name={item.icon} />
              <span>
                {item.title}
                {item.note ? <small>{item.note}</small> : null}
                {item.live ? null : <em className="tz-stubmark">нет в прототипе</em>}
              </span>
            </button>
          ))}
        </div>
      ))}
    </div>
  );
}

type Form = {
  mode: "directory" | "manual";
  payee: string;
  payeeUnp: string;
  payeeAccount: string;
  payeeBic: string;
  payeeBank: string;
  number: string;
  date: string;
  urgency: string;
  account: string;
  amount: string;
  purpose: string;
};

const STEPS = ["Получатель", "Плательщик", "Назначение", "Проверка"];
const IBAN_RE = /^BY\d{2}[A-Z0-9]{24}$/;

function normAmount(value: string): string {
  const m = /^(\d{1,13})(?:[.,](\d{1,2}))?$/.exec(value.replace(/[\s ]/g, ""));
  return m ? `${Number(m[1])}.${((m[2] ?? "") + "00").slice(0, 2)}` : "";
}

export function PaymentForm() {
  const tz = useTz();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const editId = Number(params.get("doc") ?? 0);
  const sourceId = Number(params.get("from") ?? 0);
  const source = tz.docs.find((d) => d.id === (editId || sourceId));

  const nextNumber = useMemo(() => {
    const numbers = tz.docs.map((d) => attr(d, A.number)).filter((n) => /^\d+$/.test(n)).map(Number);
    return numbers.length ? String(Math.max(...numbers) + 1) : today().split(".").reverse().join("") + "1";
  }, [tz.docs]);

  const [form, setForm] = useState<Form>({
    mode: "directory", payee: "", payeeUnp: "", payeeAccount: "", payeeBic: "", payeeBank: "",
    number: "", date: today(), urgency: "21", account: "", amount: "", purpose: "",
  }); // prettier-ignore
  // окно в приложение открывает черновик помощника сразу на последнем шаге (?step=4): поля уже заполнены
  const [step, setStep] = useState(() => (editId && params.get("step") === "4" ? 3 : 0));
  const [docId, setDocId] = useState(editId);
  const [errors, setErrors] = useState<Partial<Record<keyof Form, string>>>({});
  const [dirty, setDirty] = useState(false);
  const [seeded, setSeeded] = useState(false);
  const [pick, setPick] = useState<"" | "payee" | "account">("");
  const [leave, setLeave] = useState(false);
  const [menu, setMenu] = useState(false);
  const [hours, setHours] = useState(false);
  const [snack, setSnack] = useState("");
  const [busy, setBusy] = useState(false);
  const [signing, setSigning] = useState<Doc | null>(null);
  const [done, setDone] = useState(0);
  const createKey = useRef("");

  // начальные значения: новый документ, правка черновика или «создать такой же»
  useEffect(() => {
    if (seeded || tz.state !== "ready") return;
    const firstAccount = tz.accounts.find((a) => a.listed && tz.balances[a.number] && "amount" in (tz.balances[a.number] as object))?.number ?? tz.accounts[0]?.number ?? "";
    if (source) {
      const inDirectory = tz.directory.some((c) => c.account === attr(source, A.payeeAccount) && c.unp === attr(source, A.payeeUnp));
      setForm({
        mode: inDirectory || !attr(source, A.payee) ? "directory" : "manual",
        payee: attr(source, A.payee), payeeUnp: attr(source, A.payeeUnp), payeeAccount: attr(source, A.payeeAccount),
        payeeBic: attr(source, A.payeeBic), payeeBank: attr(source, A.payeeBank),
        number: editId ? attr(source, A.number) || nextNumber : nextNumber, date: editId ? attr(source, A.date) || today() : today(),
        urgency: attr(source, A.urgency) || "21", account: attr(source, A.account) || firstAccount,
        amount: attr(source, A.amount), purpose: attr(source, A.purpose),
      }); // prettier-ignore
    } else {
      setForm((f) => ({ ...f, number: nextNumber, account: firstAccount }));
    }
    setSeeded(true);
  }, [seeded, tz.state, tz.accounts, tz.balances, tz.directory, source, editId, nextNumber]);

  const set = (patch: Partial<Form>) => {
    setForm((f) => ({ ...f, ...patch }));
    setErrors((e) => Object.fromEntries(Object.entries(e).filter(([k]) => !(k in patch))));
    setDirty(true);
  };
  const balance = tz.balances[form.account];
  const available = balance && "amount" in balance ? balance.amount : "";

  const check = (at: number): boolean => {
    const bad: Partial<Record<keyof Form, string>> = {};
    if (at === 0) {
      if (!form.payee.trim()) bad.payee = form.mode === "directory" ? "Выберите получателя из справочника" : "Укажите наименование получателя";
      if (!/^\d{9}$/.test(form.payeeUnp.trim())) bad.payeeUnp = "УНП — девять цифр";
      if (!IBAN_RE.test(form.payeeAccount.replace(/\s/g, "").toUpperCase())) bad.payeeAccount = "Счёт — IBAN: BY и ещё 26 знаков";
      if (!/^[A-Z0-9]{8}([A-Z0-9]{3})?$/.test(form.payeeBic.trim().toUpperCase())) bad.payeeBic = "БИК — 8 или 11 знаков";
      if (!/^\d{2}\.\d{2}\.\d{4}$/.test(form.date)) bad.date = "Дата — в виде ДД.ММ.ГГГГ";
    }
    if (at === 1) {
      const amount = normAmount(form.amount);
      if (!form.account) bad.account = "Выберите счёт списания";
      if (/^\s*\d[\d\s]*[.,]\d{3,}\s*$/.test(form.amount)) bad.amount = "Не больше двух знаков после запятой: например, 12,35";
      else if (!amount || cents(amount) <= 0) bad.amount = "Сумма должна быть больше нуля";
      else if (available && cents(available) < cents(amount)) bad.amount = `На счёте не хватает ${money(fromCents(cents(amount) - cents(available)))} BYN`;
    }
    if (at === 2) {
      if (!form.purpose.trim()) bad.purpose = "Укажите назначение платежа";
      else if (form.purpose.length > 210) bad.purpose = "Не длиннее 210 знаков";
      else if ((form.purpose.match(/[A-Za-zА-Яа-яЁё]/g) ?? []).length < 5) bad.purpose = "Слишком коротко: напишите, за что платёж, — например, «за бумагу по счёту № 12»";
    }
    setErrors(bad);
    return Object.keys(bad).length === 0;
  };

  /** Создать документ в банке (если его ещё нет) и записать реквизиты: два запроса API ТЗ. */
  const save = async (): Promise<Doc> => {
    let id = docId;
    if (!id) {
      // ответ потерялся — повтор с тем же ключом вернёт тот же документ, второго не появится
      createKey.current ||= uuid();
      try {
        id = (await bank.create(tz.session, createKey.current)).id;
      } catch (err) {
        if (definite(err)) createKey.current = "";
        throw err;
      }
      setDocId(id);
    }
    const values: Record<string, string | null> = {
      [A.type]: "1", [A.urgency]: form.urgency || "21", [A.charges]: "1", [A.number]: form.number || null, [A.date]: form.date || null,
      [A.account]: form.account || null, [A.currency]: form.account ? "933" : null, [A.amount]: normAmount(form.amount) || null,
      [A.purpose]: form.purpose.trim() || null, [A.payee]: form.payee.trim() || null, [A.payeeUnp]: form.payeeUnp.trim() || null,
      [A.payeeAccount]: form.payeeAccount.replace(/\s/g, "").toUpperCase() || null, [A.payeeBic]: form.payeeBic.trim().toUpperCase() || null,
      [A.payeeBank]: form.payeeBank.trim() || null, [A.payeeCountry]: form.payeeAccount ? "112" : null,
    }; // prettier-ignore
    return bank.fill(tz.session, id, values);
  };
  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setSnack("");
    try {
      await work();
    } catch (err) {
      setSnack(err instanceof BankError ? err.message : "Не получилось сохранить документ.");
    } finally {
      setBusy(false);
    }
  };
  const saveDraft = () =>
    run(async () => {
      if (form.amount.trim() && !normAmount(form.amount)) {
        // сумму с ошибкой не стираем молча: показываем поле и просим исправить
        setStep(1);
        setErrors({ amount: "Сумма — число, копейки через запятую: 1 250,00" });
        setSnack("Черновик не сохранён: исправьте сумму или очистите поле.");
        return;
      }
      const doc = await save();
      setDirty(false);
      await tz.refresh();
      // куда попал документ, решает банк: всё заполнено — он уже ждёт подписи
      const ready = statusKind(doc) === "ready";
      tz.toast(ready ? `Документ № ${doc.id} заполнен и ждёт подписи` : `Документ № ${doc.id} сохранён в черновиках`);
      navigate(`/tz/documents?tab=${ready ? "sign" : "drafts"}&new=${doc.id}`);
    });
  const submit = () =>
    run(async () => {
      if (![0, 1, 2].every((i) => check(i))) {
        setSnack("Проверьте реквизиты: заполнены не все обязательные поля.");
        return;
      }
      const doc = await save();
      setDirty(false);
      if (statusKind(doc) !== "ready") {
        setSnack(doc.status.businessDescription || "Документ не готов к подписанию.");
        return;
      }
      setSigning(doc);
    });
  const close = () => (dirty ? setLeave(true) : navigate(-1));
  const next = () => {
    if (check(step)) setStep((s) => Math.min(s + 1, 3));
  };

  return (
    <Page
      title="Платежное поручение (BYN) внутри РБ"
      close
      back={close}
      plain
      footer={
        step < 3 ? (
          <button type="button" className="tz-primary" onClick={next}>
            Продолжить
          </button>
        ) : (
          <div className="tz-footer__row">
            <button type="button" className="tz-round tz-round--soft" onClick={() => setMenu(true)} aria-label="Другие действия">
              <Icon name="dots" />
            </button>
            <button type="button" className="tz-primary" disabled={busy} onClick={() => void submit()}>
              Подписать и отправить
            </button>
          </div>
        )
      }
    >
      <ol className="tz-steps" aria-label="Шаги">
        {STEPS.map((title, i) => (
          <li key={title} className={i === step ? "is-on" : i < step ? "is-done" : ""}>
            <button type="button" onClick={() => (i < step || [...Array(i).keys()].every((k) => check(k)) ? setStep(i) : undefined)} aria-current={i === step ? "step" : undefined}>
              <i>{i + 1}</i>
              {i === step ? <span>{title}</span> : null}
            </button>
          </li>
        ))}
      </ol>

      {step === 0 ? (
        <>
          <button type="button" className="tz-plaque" onClick={() => setHours(true)}>
            <Icon name="info" size={18} />
            <span>
              Время приема документов
              <em>Подробнее</em>
            </span>
          </button>
          <button type="button" className="tz-plaque tz-plaque--ai" onClick={() => tz.openChat()}>
            <Icon name="spark" size={18} />
            <span>
              Заполнить с помощником
              <em>Голосом или фото счёта</em>
            </span>
          </button>
          <h2 className="tz-h">Получатель</h2>
          <Segmented
            label="Откуда получатель"
            value={form.mode}
            onChange={(mode) => set({ mode })}
            options={[
              ["directory", "Из справочника"],
              ["manual", "Ввести вручную"],
            ]}
          />
          {form.mode === "directory" ? (
            <>
              <Field name="payeeAccount" label="Счет получателя" value={form.payeeAccount ? shortIban(form.payeeAccount) : ""} onPick={() => setPick("payee")} error={errors.payee || errors.payeeAccount || errors.payeeUnp || errors.payeeBic} />
              {form.payee ? (
                <div className="tz-card tz-rows tz-rows--tight">
                  <Row label="Получатель" value={form.payee} />
                  <Row label="УНП" value={form.payeeUnp} />
                  <Row label="Банк" value={[form.payeeBank, form.payeeBic].filter(Boolean).join(", ")} />
                </div>
              ) : null}
            </>
          ) : (
            <>
              <Field name="payee" label="Наименование получателя" value={form.payee} onChange={(payee) => set({ payee })} error={errors.payee} maxLength={160} />
              <Field name="payeeUnp" label="УНП получателя" value={form.payeeUnp} onChange={(v) => set({ payeeUnp: v.replace(/\D/g, "").slice(0, 9) })} error={errors.payeeUnp} inputMode="numeric" />
              <Field name="payeeAccount" label="Счет получателя (IBAN)" value={form.payeeAccount} onChange={(v) => set({ payeeAccount: v.toUpperCase() })} error={errors.payeeAccount} maxLength={34} />
              <Field name="payeeBic" label="БИК банка получателя" value={form.payeeBic} onChange={(v) => set({ payeeBic: v.toUpperCase() })} error={errors.payeeBic} maxLength={11} />
              <Field name="payeeBank" label="Наименование банка получателя" value={form.payeeBank} onChange={(payeeBank) => set({ payeeBank })} maxLength={120} />
            </>
          )}
          <h2 className="tz-h">Реквизиты документа</h2>
          <Field name="number" label="№ документа" value={form.number} onChange={(v) => set({ number: v.replace(/[^\dA-Za-zА-Яа-я/-]/g, "").slice(0, 20) })} />
          <Field name="date" label="Дата документа" value={form.date} onChange={(date) => set({ date })} error={errors.date} hint="ДД.ММ.ГГГГ" maxLength={10} />
          <Field name="urgency" label="Очередность платежа" value={form.urgency} onChange={(v) => set({ urgency: v.replace(/\D/g, "").slice(0, 2) })} inputMode="numeric" />
        </>
      ) : null}

      {step === 1 ? (
        <>
          <h2 className="tz-h">Плательщик</h2>
          <Field name="account" label="Со счета" value={form.account ? shortIban(form.account) : ""} onPick={() => setPick("account")} error={errors.account} hint={available ? `Доступно: ${money(available)} BYN` : form.account ? "Остатка по счёту в данных банка нет" : undefined} />
          <p className="tz-payer">{tz.client?.name}</p>
          <Field name="amount" label="Сумма платежа" value={form.amount} onChange={(amount) => set({ amount })} error={errors.amount} suffix="BYN" inputMode="decimal" maxLength={16} />
          <button type="button" className="tz-link tz-left" onClick={() => tz.stub("Расчёт НДС в прототипе не подключён: сумму НДС можно указать в назначении платежа.")}>
            + Указать НДС
          </button>
        </>
      ) : null}

      {step === 2 ? (
        <>
          <h2 className="tz-h">Назначение платежа</h2>
          <Field name="purpose" label="Назначение платежа" value={form.purpose} onChange={(purpose) => set({ purpose })} error={errors.purpose} hint={`${form.purpose.length} из 210`} maxLength={210} multiline />
          <Field name="category" label="Категория назначения платежа" value="OTHR" readOnly hint="Прочее: в API банка категории нет, в документ она не уходит" />
        </>
      ) : null}

      {step === 3 ? (
        <>
          <h2 className="tz-h">Проверьте документ</h2>
          <div className="tz-card tz-rows">
            <Row label="Получатель" value={form.payee} />
            <Row label="УНП получателя" value={form.payeeUnp} />
            <Row label="Счет получателя" value={iban(form.payeeAccount.replace(/\s/g, ""))} />
            <Row label="Банк получателя" value={[form.payeeBank, form.payeeBic].filter(Boolean).join(", ")} />
            <Row label="Со счета" value={iban(form.account)} />
            <Row label="Сумма" value={`${money(normAmount(form.amount))} BYN`} />
            <Row label="Назначение платежа" value={form.purpose} />
            <Row label="№ и дата документа" value={`${form.number} от ${form.date}`} />
            <Row label="Очередность платежа" value={form.urgency} />
          </div>
          <p className="tz-muted tz-note">После кнопки «Подписать и отправить» банк пришлёт одноразовый код. Без кода документ не уйдёт.</p>
        </>
      ) : null}

      {pick === "payee" ? (
        <Sheet title="Справочник контрагентов" onClose={() => setPick("")}>
          {tz.directory.length === 0 ? <p className="tz-muted">В справочнике банка у организации нет контрагентов. Введите получателя вручную.</p> : null}
          {tz.directory.map((c) => (
            <button
              key={c.counterparty_id + c.account}
              type="button"
              className={`tz-pick${c.account === form.payeeAccount ? " is-on" : ""}`}
              onClick={() => {
                set({ payee: c.name, payeeUnp: c.unp, payeeAccount: c.account, payeeBic: c.bic, payeeBank: c.bank });
                setPick("");
              }}
            >
              <strong>{c.name}</strong>
              <small>
                УНП {c.unp} · {iban(c.account)}
              </small>
            </button>
          ))}
        </Sheet>
      ) : null}
      {pick === "account" ? (
        <Sheet title="Счет списания" onClose={() => setPick("")}>
          {tz.accounts.length === 0 ? <p className="tz-muted">У организации нет счетов: платёж создать не с чего.</p> : null}
          {tz.accounts.map((a) => {
            const b = tz.balances[a.number];
            return (
              <button
                key={a.number}
                type="button"
                className={`tz-pick${a.number === form.account ? " is-on" : ""}`}
                onClick={() => {
                  set({ account: a.number });
                  setPick("");
                }}
              >
                <strong>{iban(a.number)}</strong>
                <small>
                  {accountTitle(a)} · {b && "amount" in b ? `${money(b.amount)} BYN` : "остатка в данных банка нет"}
                </small>
              </button>
            );
          })}
        </Sheet>
      ) : null}
      {menu ? (
        <Sheet title="Действия с документом" onClose={() => setMenu(false)}>
          <button
            type="button"
            className="tz-pick"
            disabled={busy}
            onClick={() => {
              setMenu(false);
              void saveDraft();
            }}
          >
            <strong>Сохранить как черновик</strong>
            <small>Заполнен целиком — появится в «На подпись», иначе в «Черновиках»</small>
          </button>
          <button type="button" className="tz-pick" onClick={() => { setMenu(false); tz.stub("Шаблоны в прототипе — это избранные документы: звезда на карточке документа."); }}>
            <strong>Сохранить как шаблон</strong>
            <small>Через избранное на карточке документа</small>
          </button>
        </Sheet>
      ) : null}
      {hours ? (
        <Dialog
          title="Время приема документов"
          text="В прототипе документы принимаются круглосуточно. Исполнение не мгновенное: после подписи статус «В обработке» сменится на «Исполнен»."
          onClose={() => setHours(false)}
        />
      ) : null}
      {leave ? (
        <Dialog
          text="Сохранить документ как черновик? При выходе с экрана редактирования данные будут потеряны."
          onClose={() => setLeave(false)}
          actions={
            <>
              <button type="button" className="tz-link" onClick={() => setLeave(false)}>
                Отмена
              </button>
              <button type="button" className="tz-link" onClick={() => navigate(-1)}>
                Выйти
              </button>
              <button
                type="button"
                className="tz-link"
                onClick={() => {
                  setLeave(false);
                  void saveDraft();
                }}
              >
                Сохранить
              </button>
            </>
          }
        />
      ) : null}
      {signing ? (
        <SignSheet
          doc={signing}
          onClose={() => {
            setSigning(null);
            void tz.reload();
            tz.toast("Документ ждёт подписи в «Документы → На подпись»");
            navigate(`/tz/documents/${signing.id}`, { replace: true });
          }}
          onDone={(signed) => {
            setSigning(null);
            setDone(signed.id);
            void tz.reload();
          }}
        />
      ) : null}
      {done ? (
        <Dialog
          title="Документ принят банком"
          text="Это ещё не исполнение: дальше проверки банка и расчёт, статус обновится на «Исполнен»."
          onClose={() => navigate(`/tz/documents/${done}`, { replace: true })}
          actions={
            <button type="button" className="tz-link" onClick={() => navigate(`/tz/documents/${done}`, { replace: true })}>
              К документу
            </button>
          }
        />
      ) : null}
      {snack ? (
        <div className="tz-snack" role="alert">
          <span>{snack}</span>
          <button type="button" onClick={() => setSnack("")}>
            ОК
          </button>
        </div>
      ) : null}
    </Page>
  );
}
