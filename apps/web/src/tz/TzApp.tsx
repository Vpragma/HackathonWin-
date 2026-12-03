// Оболочка банка из ТЗ: приложение по образцу демо-сборки организатора (work/tz/app/video/INDEX.md).
// Название и знак — свои. Данные — из имитации API ТЗ; чего в API нет — окно «В прототипе не подключено».
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Navigate, Link, Route, Routes, useLocation, useNavigate } from "react-router";

import { A, attr, bank, BankError, type Client, type ClientRow, type Counterparty, type Doc, type FaultMode, type Faults, isCleared, isIncoming, loadSession, saveSession, type Session } from "./api";
import { Assistant } from "./Assistant";
import { CheckList, Faults as FaultsPage, FaultStrip } from "./Check";
import { BackChat, useBackChat } from "./backchat";
import { seen } from "./fresh";
import { backToWindow, useTabTransition } from "./motion";
import { Privacy } from "./Privacy";
import { CreateList, PaymentForm } from "./Create";
import { DocumentCard, Documents } from "./Documents";
import { Stats } from "./Stats";
import { AccountSettings, Home, Requisites, Statement } from "./Home";
import { About, ActionLog, BankDay, BankRequisites, Credits, Info, Products, Profile } from "./More";
import { Dialog, Empty, Icon, Page } from "./ui";
import "./tokens.css";
import "./tz.css";

export const BRAND = "Бизнес-кабинет";
export const BRAND_NOTE = "Прототип для хакатона. Все данные вымышлены.";

export type Balance = { amount: string } | { missing: true } | { failed: true };
export type Prefs = { hidden: string[]; order: string[]; totalFirst: boolean };
export type Account = { number: string; listed: boolean };

type Tz = {
  session: Session;
  client: Client | null;
  accounts: Account[];
  balances: Record<string, Balance | undefined>;
  /** Документы клиента: платежи и черновики. Поступления — отдельно, в `incomes`. */
  docs: Doc[];
  incomes: Doc[];
  directory: Counterparty[];
  state: "loading" | "ready" | "error";
  error: string;
  reload: () => Promise<void>;
  /** Перечитать данные, не меняя экран: без «Загрузка…»; банк не ответил — остаётся то, что было. */
  refresh: () => Promise<void>;
  logout: () => void;
  enter: (clientId: number, keep?: boolean) => Promise<void>;
  stub: (what?: string) => void;
  toast: (text: string) => void;
  /** Открыть вкладку помощника; с фразой — она сразу уходит помощнику. `back` — куда вернуть кнопкой «Назад» (и каким
   * клиентом): так «Проверка по ТЗ» не теряет ни страницу, ни прежнего клиента. */
  openChat: (say?: string, back?: { path: string; clientId: number; state?: unknown }) => void;
  prefs: Prefs;
  savePrefs: (prefs: Prefs) => void;
  /** Учебные сбои, включённые на экране «Сбои банка». */
  faults: Faults;
  setFault: (endpoint: string, mode: FaultMode | "off") => Promise<void>;
};

const Ctx = createContext<Tz | null>(null);

export function useTz(): Tz {
  const value = useContext(Ctx);
  if (!value) throw new Error("useTz вне оболочки банка из ТЗ");
  return value;
}

/** Внутри «окна в приложение»: данные уже есть — заглушек «Загрузка…» в окне нет (запись 02.12 11:15). */
export function TzReady({ children }: { children: ReactNode }) {
  const tz = useTz();
  const value = useMemo<Tz>(() => (tz.state === "loading" ? { ...tz, state: "ready" } : tz), [tz]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

const NO_PREFS: Prefs = { hidden: [], order: [], totalFirst: false };

function loadPrefs(clientId: number): Prefs {
  try {
    const raw = localStorage.getItem(`tz.prefs.${clientId}`);
    return raw ? { ...NO_PREFS, ...(JSON.parse(raw) as Partial<Prefs>) } : NO_PREFS;
  } catch {
    return NO_PREFS;
  }
}

/** Вход: выбор клиента из данных организаторов. Пароля нет — это учебный стенд на вымышленных данных. */
function Login({ onEnter }: { onEnter: (clientId: number) => Promise<void> }) {
  const [rows, setRows] = useState<ClientRow[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(0);
  const load = useCallback(() => {
    setError("");
    setRows(null);
    bank
      .clients()
      .then(setRows)
      .catch((err: unknown) => setError(err instanceof BankError ? err.message : "Не удалось получить список клиентов."));
  }, []);
  useEffect(load, [load]);
  const pick = async (id: number) => {
    setBusy(id);
    try {
      await onEnter(id);
    } catch (err) {
      setError(err instanceof BankError ? err.message : "Не удалось войти.");
    } finally {
      setBusy(0);
    }
  };
  return (
    <div className="tz-login">
      <div className="tz-login__brand">
        <span className="tz-mark" aria-hidden="true">
          <i />
        </span>
        <h1>{BRAND}</h1>
        <p>{BRAND_NOTE}</p>
      </div>
      <section className="tz-card tz-login__list" aria-label="Выбор клиента">
        <h2>Войти как</h2>
        {error ? (
          <div className="tz-login__error" role="alert">
            <p>{error}</p>
            <button type="button" className="tz-link" onClick={load}>
              Обновить
            </button>
          </div>
        ) : rows === null ? (
          <p className="tz-muted">Загрузка клиентов…</p>
        ) : (
          rows.map((c) => (
            <button key={c.id} type="button" className="tz-login__row" disabled={busy !== 0} onClick={() => void pick(c.id)}>
              <span className="tz-avatar" aria-hidden="true">
                {(c.type ?? "•").slice(0, 3)}
              </span>
              <span className="tz-login__name">
                <strong>{c.name}</strong>
                <small>
                  № {c.id} · счетов: {c.accounts} · документов: {c.documents}
                </small>
              </span>
              <Icon name="chevron" size={18} />
            </button>
          ))
        )}
      </section>
    </div>
  );
}

const TABS: [string, string, string][] = [
  ["/tz", "home", "Главная"],
  ["/tz/documents", "docs", "Документы"],
  ["/tz/assistant", "spark", "Помощник"],
  ["/tz/create", "plus", "Создать"],
  // «Ещё» — продукты и инфо одной вкладкой: меню симметрично, два — помощник — два (запись 02.12 09:40)
  ["/tz/info", "grid", "Ещё"],
];

const TAB_PATHS = new Set([...TABS.map(([to]) => to), "/tz/products"]);

function BottomNav() {
  const { pathname } = useLocation();
  return (
    <nav className="tz-nav" aria-label="Разделы">
      {TABS.map(([to, icon, title]) => {
        const active = pathname === to || (to === "/tz/info" && pathname === "/tz/products") || (to === "/tz/documents" && pathname === "/tz/stats");
        return (
          <Link key={to} to={to} aria-current={active ? "page" : undefined}
            className={[active && "is-on", icon === "spark" && "tz-nav__ai"].filter(Boolean).join(" ")}>
            <Icon name={icon} size={24} />
            <span>{title}</span>
            {icon === "spark" && !seen("opened") ? <em className="tz-nav__new">Новое</em> : null}
          </Link>
        );
      })}
    </nav>
  );
}

/** Экраны с нижним меню: пять разделов. Остальные экраны — второго уровня, меню на них нет (как в образце). */
function Shell({ children }: { children: ReactNode }) {
  const toChat = useBackChat();
  return (
    <div className="tz-screen">
      <div className="tz-scroll">
        {toChat ? (
          // вкладка открыта из окна помощника: возврат — строкой шапки, а не плавающей кнопкой (запись 02.12 11:15)
          <div className="tz-backbar">
            <button type="button" className="tz-tochat" onClick={toChat}>
              <Icon name="back" size={18} />К разговору
            </button>
          </div>
        ) : null}
        <FaultStrip />
        {children}
      </div>
    </div>
  );
}

/** Экран второго уровня: банк не ответил, данных клиента нет — честная ошибка с «Обновить» вместо вечной загрузки. */
function Guard({ children }: { children: ReactNode }) {
  const tz = useTz();
  if (tz.state !== "error" || tz.client) return <>{children}</>;
  return (
    <Page title="Банк не отвечает" back="/tz">
      <div className="tz-card">
        <Empty
          art="error"
          title="Произошла ошибка при получении данных"
          text={tz.error}
          action={
            <button type="button" className="tz-link" onClick={() => void tz.reload()}>
              Обновить
            </button>
          }
        />
      </div>
    </Page>
  );
}

export default function TzApp() {
  const [session, setSession] = useState<Session | null>(() => loadSession());
  const [client, setClient] = useState<Client | null>(null);
  const [balances, setBalances] = useState<Record<string, Balance | undefined>>({});
  const [docs, setDocs] = useState<Doc[]>([]);
  const [directory, setDirectory] = useState<Counterparty[]>([]);
  const [state, setState] = useState<Tz["state"]>("loading");
  const [error, setError] = useState("");
  const [stubText, setStubText] = useState<string | null>(null);
  const [toastText, setToastText] = useState("");
  const [returnTo, setReturnTo] = useState<{ path: string; clientId: number; state?: unknown } | null>(null);
  const [say, setSay] = useState<{ text: string; n: number } | null>(null);
  const [prefs, setPrefs] = useState<Prefs>(NO_PREFS);
  const [backChat, setBackChat] = useState(false);
  const [faults, setFaults] = useState<Faults>({});
  const navigate = useNavigate();
  const location = useLocation();
  const shown = useTabTransition(TAB_PATHS);
  const turn = useRef(0);

  useEffect(() => {
    document.title = BRAND;
  }, []);

  const logout = useCallback(() => {
    const mine = loadSession();
    if (mine) void bank.logout(mine);
    saveSession(null);
    setSession(null);
    setClient(null);
    setDocs([]);
    setBalances({});
    setFaults({});
    setSay(null);
    navigate("/tz", { replace: true });
  }, [navigate]);

  const load = useCallback(
    async (s: Session, quiet = false) => {
      const mine = ++turn.current;
      if (!quiet) {
        setState("loading");
        setError("");
      }
      // сбои спрашиваем отдельно: при включённом сбое данные клиента могут не прийти, а переключатель обязан работать
      bank
        .faults(s)
        .then((f) => mine === turn.current && setFaults(f.faults))
        .catch(() => undefined);
      try {
        const [c, d, cp] = await Promise.all([bank.client(s), bank.documents(s), bank.counterparties(s)]);
        if (mine !== turn.current) return;
        setClient(c);
        setDocs(d);
        setDirectory(cp);
        setState("ready");
        // остатки — по одному запросу на счёт, как в описании API; нет остатка в данных — так и показываем
        const numbers = accountsOf(c, d.filter((x) => !isIncoming(x, c.accounts ?? []))).map((a) => a.number);
        // прежние остатки не стираем: при перечитывании экран не мигает «…»; при смене клиента их чистят enter и logout
        await Promise.all(
          numbers.map(async (number) => {
            let value: Balance;
            try {
              value = { amount: (await bank.balance(s, number)).balance };
            } catch (err) {
              value = err instanceof BankError && (err.status === 404 || err.status === 403) ? { missing: true } : { failed: true };
            }
            if (mine === turn.current) setBalances((prev) => ({ ...prev, [number]: value }));
          }),
        );
      } catch (err) {
        if (mine !== turn.current) return;
        if (err instanceof BankError && err.status === 401) {
          logout(); // пропуск истёк или банк перезапущен: на вход
          return;
        }
        if (quiet) return;
        setError(err instanceof BankError ? err.message : "Не удалось получить данные банка.");
        setState("error");
      }
    },
    [logout],
  );

  // данные читаются при входе, а не при каждом переходе: load меняется вместе с navigate на любой смене экрана
  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => {
    if (!session) return;
    setPrefs(loadPrefs(session.clientId));
    void loadRef.current(session);
  }, [session]);

  const enter = useCallback(
    async (clientId: number, keep = false) => {
      const next = await bank.login(clientId);
      saveSession(next);
      setClient(null);
      setDocs([]);
      setBalances({});
      setFaults({});
      setSay(null); // фраза прошлого клиента новому не уходит
      setSession(next);
      // «Проверка по ТЗ» переживает смену клиента: жюри проходит её по строкам
      navigate(keep && window.location.pathname.startsWith("/tz/") ? window.location.pathname : "/tz", { replace: true });
    },
    [navigate],
  );

  const toast = useCallback((text: string) => {
    setToastText(text);
    window.setTimeout(() => setToastText((cur) => (cur === text ? "" : cur)), 3200);
  }, []);

  const value = useMemo<Tz | null>(() => {
    if (!session) return null;
    const own = client?.accounts ?? [];
    const live = docs.filter((d) => !isCleared(d));
    const paid = live.filter((d) => !isIncoming(d, own));
    return {
      session,
      client,
      accounts: client ? accountsOf(client, paid) : [],
      balances,
      docs: paid,
      incomes: live.filter((d) => isIncoming(d, own)),
      directory,
      state,
      error,
      reload: () => load(session),
      refresh: () => load(session, true),
      logout,
      enter,
      stub: (what) => setStubText(what ?? ""),
      toast,
      openChat: (text, back) => {
        setReturnTo(back ?? null);
        navigate("/tz/assistant");
        if (text) setSay((prev) => ({ text, n: (prev?.n ?? 0) + 1 }));
      },
      faults,
      setFault: async (endpoint, mode) => {
        const changed = await bank.setFault(session, endpoint, mode);
        setFaults(changed.faults);
        // сбой сняли — данные приложения перечитываются; включили — экраны покажут свою ошибку при следующем запросе
        if (Object.keys(changed.faults).length === 0) void load(session);
      },
      prefs,
      savePrefs: (next) => {
        setPrefs(next);
        try {
          localStorage.setItem(`tz.prefs.${session.clientId}`, JSON.stringify(next));
        } catch {
          // настройки останутся до закрытия вкладки
        }
      },
    };
  }, [session, client, docs, balances, directory, state, error, load, logout, enter, toast, prefs, faults, navigate]);

  const opened = Boolean((location.state as { fromChat?: boolean } | null)?.fromChat);
  useEffect(() => {
    if (opened) setBackChat(true);
    else if (location.pathname === "/tz/assistant") setBackChat(false);
  }, [opened, location.pathname]);
  // видимая область телефона (запись 02.12 11:15): с открытой клавиатурой приложение — ровно над ней, без прыжков
  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return;
    const fit = () => {
      const app = document.querySelector<HTMLElement>(".tz-app");
      if (!app) return;
      app.style.setProperty("--tz-vvh", `${Math.round(vv.height)}px`);
      app.style.setProperty("--tz-vvt", `${Math.round(vv.offsetTop)}px`);
    };
    fit();
    vv.addEventListener("resize", fit);
    vv.addEventListener("scroll", fit);
    return () => {
      vv.removeEventListener("resize", fit);
      vv.removeEventListener("scroll", fit);
    };
  }, []);

  if (!session || !value) {
    return (
      <div className="tz-app">
        <div className="tz-frame">
          <Login onEnter={enter} />
        </div>
      </div>
    );
  }
  // экран открыт из окна помощника: в шапке — «← К разговору» (записи 07:40, А и 11:15) — до возвращения в разговор,
  // даже если на экране сменили отбор или открыли документ
  const fromChat = backChat && location.pathname !== "/tz/assistant";
  const toChat = fromChat ? () => backToWindow(() => navigate("/tz/assistant")) : null;
  return (
    <Ctx.Provider value={value}>
      <div className="tz-app" data-path={shown.pathname}>
        <div className="tz-frame">
          <BackChat.Provider value={toChat}>
          <Routes location={shown}>
            <Route index element={<Shell><Home /></Shell>} />
            <Route path="assistant" element={<Shell>{null}</Shell>} />
            <Route path="requisites/:account" element={<Guard><Requisites /></Guard>} />
            <Route path="statement/:account" element={<Guard><Statement /></Guard>} />
            <Route path="accounts" element={<Guard><AccountSettings /></Guard>} />
            <Route path="documents" element={<Shell><Documents /></Shell>} />
            <Route path="stats" element={<Guard><Stats /></Guard>} />
            <Route path="documents/:id" element={<Guard><DocumentCard /></Guard>} />
            <Route path="create" element={<Shell><CreateList /></Shell>} />
            <Route path="create/payment" element={<Guard><PaymentForm /></Guard>} />
            <Route path="products" element={<Shell><Products /></Shell>} />
            <Route path="info" element={<Shell><Info /></Shell>} />
            <Route path="profile" element={<Guard><Profile /></Guard>} />
            <Route path="actions" element={<ActionLog />} />
            <Route path="faults" element={<FaultsPage />} />
            <Route path="check" element={<CheckList />} />
            <Route path="privacy" element={<Privacy />} />
            <Route path="bank" element={<Guard><BankRequisites /></Guard>} />
            <Route path="bank-day" element={<BankDay />} />
            <Route path="about" element={<About />} />
            <Route path="credits" element={<Guard><Credits /></Guard>} />
            <Route path="*" element={<Navigate to="/tz" replace />} />
          </Routes>
          </BackChat.Provider>
          {/* разговор живёт, пока человек ходит по вкладкам: вкладка «Помощник» только показывает его */}
          <Assistant
            key={session.accessToken}
            hidden={shown.pathname !== "/tz/assistant"}
            say={say}
            onClose={() => undefined}
            back={returnTo ? { label: returnTo.path === "/tz/check" ? "К проверке по ТЗ" : "Назад", go: () => {
              const to = returnTo;
              setReturnTo(null);
              if (to.clientId !== session.clientId) void enter(to.clientId, true).then(() => navigate(to.path, { state: to.state }));
              else navigate(to.path, { state: to.state });
            } } : undefined}
          />
          {(TAB_PATHS.has(location.pathname) || location.pathname === "/tz/stats") && <BottomNav />}
          {stubText !== null ? (
            <Dialog
              title="В прототипе не подключено"
              text={stubText || "Этот раздел есть в приложении-образце, но в прототипе он не подключён: в API банка для него нет данных."}
              onClose={() => setStubText(null)}
            />
          ) : null}
          {toastText ? (
            <div className="tz-toast" role="status">
              {toastText}
            </div>
          ) : null}
        </div>
      </div>
    </Ctx.Provider>
  );
}

/** Счета клиента: из его карточки и — с пометкой — те, с которых шли платежи, но в карточке их нет. */
export function accountsOf(client: Client, docs: Doc[]): Account[] {
  const listed = (client.accounts ?? []).filter(Boolean);
  const used: string[] = [];
  for (const d of docs) {
    const number = attr(d, A.account);
    if (number && !listed.includes(number) && !used.includes(number)) used.push(number);
  }
  return [...listed.map((number) => ({ number, listed: true })), ...used.map((number) => ({ number, listed: false }))];
}
