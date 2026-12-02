import { useCallback, useEffect, useMemo, useRef, useState, type ComponentType } from "react";
import { useLocation, useNavigate } from "react-router";
import { ApiError } from "../api/errors";
import { Icon, type IconName } from "../components/Icon";
import { useNarrow } from "../components/useNarrow";
import { config } from "../config";
import { ThemeToggle } from "../shell/ThemeToggle";
import { httpAdminApi, savedToken, saveToken, type AdminApi } from "./api";
import { ClientsSection, ExamSection, ReportsSection, SecuritySection, StandSection, TextsSection } from "./Check";
import { ModelSection, OperationsSection, PendingBar, RulesSection, StopSection } from "./Control";
import { mockAdminApi } from "./mock";
import { at, type AdminKey } from "./text";
import type { Header, Person, SectionName } from "./types";
import { Button, DeskProvider, errorText, Pill, type Desk } from "./ui";
import { JournalSection, OverviewSection, QueueSection, RatingsSection } from "./Watch";
import "../tz/tokens.css";
import "./admin.css";

const GROUPS: { title: AdminKey; items: { id: SectionName; icon: IconName }[] }[] = [
  {
    title: "nav.watch",
    items: [
      { id: "overview", icon: "analytics" },
      { id: "journal", icon: "table" },
      { id: "queue", icon: "assistant" },
      { id: "ratings", icon: "check" },
    ],
  },
  {
    title: "nav.control",
    items: [
      { id: "stop", icon: "stop" },
      { id: "operations", icon: "grid" },
      { id: "rules", icon: "shield" },
      { id: "model", icon: "sliders" },
      { id: "clients", icon: "wallet" },
      { id: "texts", icon: "documents" },
    ],
  },
  {
    title: "nav.check",
    items: [
      { id: "exam", icon: "pen" },
      { id: "security", icon: "lock" },
      { id: "stand", icon: "phone" },
      { id: "reports", icon: "download" },
    ],
  },
];

const VIEWS: Record<SectionName, ComponentType<{ query: URLSearchParams }>> = {
  overview: OverviewSection,
  journal: JournalSection,
  queue: QueueSection,
  ratings: RatingsSection,
  operations: OperationsSection,
  rules: RulesSection,
  model: ModelSection,
  exam: ExamSection,
  security: SecuritySection,
  clients: ClientsSection,
  texts: TextsSection,
  stand: StandSection,
  stop: StopSection,
  reports: ReportsSection,
};

function isSection(value: string): value is SectionName {
  return value in VIEWS;
}

/** Пульт банка — своя страница со своим входом: клиентский пропуск сюда не подходит, и наоборот. */
export default function AdminApp() {
  const [token, setToken] = useState<string | null>(savedToken);
  const [expired, setExpired] = useState(false);
  const tokenRef = useRef(token);
  tokenRef.current = token;
  const api = useMemo<AdminApi>(() => (config.apiMode === "mock" ? mockAdminApi(() => tokenRef.current) : httpAdminApi(() => tokenRef.current)), []);
  useEffect(() => {
    document.title = at("title");
  }, []);
  const enter = useCallback((value: string | null, gone = false) => {
    saveToken(value);
    setToken(value);
    setExpired(gone);
  }, []);
  if (!token) return <StaffLogin api={api} expired={expired} onEnter={(t) => enter(t)} />;
  return <DeskShell api={api} onExit={(gone) => enter(null, gone)} />;
}

function StaffLogin({ api, expired, onEnter }: { api: AdminApi; expired: boolean; onEnter: (token: string) => void }) {
  const [people, setPeople] = useState<Person[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [needPassword, setNeedPassword] = useState(false);
  const [chosen, setChosen] = useState<Person | null>(null);
  const [password, setPassword] = useState("");
  useEffect(() => {
    api
      .staff()
      .then((r) => {
        setPeople(r.items);
        setNeedPassword(Boolean(r.password));
      })
      .catch((err: unknown) => setError(err instanceof ApiError && err.status === 404 ? at("login.unavailable") : errorText(err)));
  }, [api]);
  const login = (id: string, secret?: string) => {
    setError(null);
    api
      .login(id, secret)
      .then((r) => onEnter(r.token))
      .catch((err: unknown) => {
        setPassword("");
        setError(errorText(err));
      });
  };
  // Дома вход кнопкой; на сайте по ссылке кнопка роли открывает поле пароля.
  const pick = (p: Person) => (needPassword ? (setError(null), setPassword(""), setChosen(p)) : login(p.id));
  return (
    <main className="adm-login">
      <header className="adm-login__head">
        <p className="adm-brand">{at("title")}</p>
        <ThemeToggle />
      </header>
      <h1>{at("login.title")}</h1>
      <p className="adm-lead">{expired ? at("login.expired") : at(needPassword ? "login.lead_password" : "login.lead")}</p>
      {error ? (
        <p className="adm-note" data-tone="error" role="alert">
          <Icon name="alert" size={18} />
          <span>{error}</span>
        </p>
      ) : null}
      {chosen ? (
        <form
          className="adm-password"
          onSubmit={(e) => {
            e.preventDefault();
            if (password) login(chosen.id, password);
          }}
        >
          <p className="adm-people__role">{chosen.role_title}</p>
          <p className="adm-people__name">{chosen.name}</p>
          <label className="adm-field">
            <span className="adm-field__label">{at("login.password")}</span>
            <input className="adm-input" type="password" autoComplete="current-password" maxLength={200} autoFocus value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          <div className="adm-actions">
            <Button kind="main" type="submit" disabled={!password}>
              {at("login.enter")}
            </Button>
            <Button onClick={() => setChosen(null)}>{at("login.back")}</Button>
          </div>
        </form>
      ) : null}
      <ul className="adm-people" hidden={chosen !== null}>
        {(people ?? []).map((p) => (
          <li key={p.id}>
            <div>
              <p className="adm-people__role">{p.role_title}</p>
              <p className="adm-people__name">{p.name}</p>
              <p className="adm-muted">{at(`login.roles.${p.role}`)}</p>
            </div>
            <Button kind="main" onClick={() => pick(p)} label={`${at("login.enter")}: ${p.role_title}, ${p.name}`}>
              {at("login.enter")}
            </Button>
          </li>
        ))}
      </ul>
      <a className="adm-login__client" href="/">
        {at("login.client")}
      </a>
    </main>
  );
}

const HEADER_MS = 4000;

function DeskShell({ api, onExit }: { api: AdminApi; onExit: (expired: boolean) => void }) {
  const [header, setHeader] = useState<Header | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [menu, setMenu] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const narrow = useNarrow();
  const reload = useCallback(() => setTick((n) => n + 1), []);
  const expire = useCallback(() => onExit(true), [onExit]);
  useEffect(() => {
    let alive = true;
    api
      .header()
      .then((h) => {
        if (!alive) return;
        setHeader(h);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        if (err instanceof ApiError && err.status === 401) expire();
        else setError(errorText(err));
      });
    return () => {
      alive = false;
    };
  }, [api, tick, expire]);
  useEffect(() => {
    const timer = window.setInterval(reload, HEADER_MS);
    return () => window.clearInterval(timer);
  }, [reload]);
  const open = useCallback(
    (section: string, query = "") => {
      setMenu(false);
      navigate(`/admin/${section}${query ? `?${query}` : ""}`);
    },
    [navigate],
  );
  const desk = useMemo<Desk | null>(() => (header ? { api, header, reload, setHeader, expire, open } : null), [api, header, reload, expire, open]);
  if (!desk || !header) {
    return (
      <main className="adm-login">
        <p className="adm-lead" role="status">
          {error ?? at("common.working")}
        </p>
        {error ? <Button onClick={reload}>{at("common.retry")}</Button> : null}
      </main>
    );
  }
  const asked = location.pathname.split("/")[2] ?? "";
  const mine = header.me.sections;
  const section: SectionName = isSection(asked) && mine.includes(asked) ? asked : (mine[0] ?? "overview");
  const View = VIEWS[section];
  const exit = () => {
    void api.logout().catch(() => undefined);
    onExit(false);
  };
  const badge = (id: SectionName): number => (id === "queue" ? header.waiting : id === "ratings" ? header.bad_ratings : 0);
  const nav = (
    <nav className="adm-nav" aria-label={at("nav.label")}>
      {GROUPS.map((g) => {
        const items = g.items.filter((i) => mine.includes(i.id));
        if (!items.length) return null;
        return (
          <div key={g.title} className="adm-nav__group">
            <p className="adm-nav__title">{at(g.title)}</p>
            {items.map((i) => (
              <button key={i.id} type="button" className="adm-nav__item" aria-current={i.id === section ? "page" : undefined} data-alarm={i.id === "stop" && header.stop_level > 0 ? "true" : undefined} onClick={() => open(i.id)}>
                <Icon name={i.icon} size={20} />
                <span>{at(`nav.${i.id}`)}</span>
                {badge(i.id) ? <b className="adm-nav__badge num">{badge(i.id)}</b> : null}
              </button>
            ))}
          </div>
        );
      })}
    </nav>
  );
  const person = (
    <div className="adm-me">
      <div>
        <p className="adm-me__name">{header.me.name}</p>
        <p className="adm-muted">{header.me.role_title}</p>
      </div>
      <button type="button" className="adm-iconbtn" aria-label={at("nav.logout")} title={at("nav.logout")} onClick={exit}>
        <Icon name="logout" size={20} />
      </button>
    </div>
  );
  return (
    <DeskProvider value={desk}>
      <div className="adm" data-narrow={narrow ? "true" : undefined}>
        {narrow ? (
          <header className="adm-top">
            <button type="button" className="adm-btn" data-kind="quiet" aria-expanded={menu} onClick={() => setMenu(!menu)}>
              <Icon name={menu ? "close" : "grid"} size={20} />
              <span>{at("nav.menu")}</span>
            </button>
            <p className="adm-top__title">{at("title")}</p>
            <ThemeToggle compact />
          </header>
        ) : (
          <aside className="adm-side">
            <p className="adm-brand">{at("title")}</p>
            {nav}
            <div className="adm-side__foot">
              {person}
              <ThemeToggle />
            </div>
          </aside>
        )}
        {narrow && menu ? (
          <div className="adm-sheet">
            {nav}
            {person}
          </div>
        ) : null}
        <main className="adm-main" id="main">
          <div className="adm-page">
            <div className="adm-head">
              <h1>{at(`nav.${section}`)}</h1>
              {header.stop_level > 0 ? <Pill tone="danger">{at(header.stop_level === 1 ? "stop.chip_1" : "stop.chip_2")}</Pill> : null}
            </div>
            <PendingBar />
            <View key={section} query={new URLSearchParams(location.search)} />
          </div>
        </main>
      </div>
    </DeskProvider>
  );
}
