import { useEffect, useState, type FormEvent } from "react";
import { ApiError, type DemoProfile } from "../api";
import { bankBAvailable, bankName, chooseBank, currentBank, type BankId } from "../bankChoice";
import { Icon } from "../components/Icon";
import { useSession } from "../session/SessionProvider";
import { savedGuest } from "../session/guest";
import { useSite } from "../site/useSite";
import type { LoginOptions } from "../api/bank";
import { t } from "../texts";
import { AssistantMark } from "../v4/Brand";
import { assistantName, useFace } from "../v4/face";
import "../site/site.css";

/**
 * Что сказать человеку, если вход не удался. Текст банка (BankErrorBody.message) человеку как есть
 * не показывается (CONTRACTS.md, раздел 7) — он уходит только в консоль разработчика.
 */
export function loginErrorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.message) console.warn(`Вход: ${err.code} ${err.message}`);
    if (err.code === "GUESTS_CLOSED") return t("login.guests_closed");
    if (err.code === "GUESTS_FULL") return t("login.errors.guests_full");
    if (err.code === "GUEST_LIMIT") return t("login.errors.guest_limit");
    if (err.code === "LOGIN_FAILED") return t("login.errors.wrong_password");
    if (err.code === "LOGIN_PAUSE") return t("login.errors.login_pause");
    if (err.code === "LOGIN_CLOSED") return t("login.errors.login_closed");
    if (err.isNetwork || err.status >= 500) return t("login.errors.bank_unavailable");
    if (err.isUnauthorized) return t("login.errors.session_expired");
    return t("login.errors.demo_unavailable");
  }
  return t("login.errors.bank_unavailable");
}

type Way = "guest" | "client" | null;

/** Готовые клиенты — строками с делом: в выпадающем списке на телефоне дело обрезалось бы. */
function ClientPick({ clients, value, onPick }: { clients: LoginOptions["clients"]; value: string; onPick: (login: string) => void }) {
  return (
    <fieldset className="login__pick">
      <legend>{t("login.client_label")}</legend>
      {clients.map((c) => (
        <label key={c.login} className="login__client" data-on={c.login === value ? "true" : undefined}>
          <input type="radio" name="client" className="visually-hidden" checked={c.login === value} onChange={() => onPick(c.login)} />
          <span className="login__client-name">{c.name}</span>
          {c.about ? <span className="login__client-about">{c.about}</span> : null}
        </label>
      ))}
    </fieldset>
  );
}

/** Вход. Дома — одной кнопкой, без пароля; на сайте по ссылке — гость, готовый клиент и сотрудник (docs/21, 1.1). */
export function LoginScreen() {
  const { api, loginDemo, loginGuest, resumeGuest, loginPassword, endReason } = useSession();
  const site = useSite();
  const face = useFace();
  const [busy, setBusy] = useState<DemoProfile | "guest" | "resume" | "password" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [bank, setBank] = useState<BankId>(currentBank);
  const [twoBanks, setTwoBanks] = useState(false);
  const [options, setOptions] = useState<LoginOptions | null>(null);
  const [way, setWay] = useState<Way>(null);
  const [login, setLogin] = useState("main");
  const [password, setPassword] = useState("");
  const [picked, setPicked] = useState("");
  const guest = savedGuest(bank);

  // Второй банк показываем, только если он запущен; не отвечает — входим в первый, как раньше.
  useEffect(() => {
    const ctl = new AbortController();
    void bankBAvailable(ctl.signal).then((ok) => {
      if (ctl.signal.aborted) return;
      setTwoBanks(ok);
      if (!ok && currentBank() === "b") {
        chooseBank("a");
        setBank("a");
      }
    });
    return () => ctl.abort();
  }, []);

  useEffect(() => {
    let alive = true;
    api.bank
      .loginOptions()
      .then((o) => {
        if (!alive) return;
        setOptions(o);
        setLogin((was) => (o.clients.some((c) => c.login === was) ? was : (o.clients[0]?.login ?? "main")));
      })
      .catch(() => alive && setOptions(null));
    return () => {
      alive = false;
    };
  }, [api, bank]);

  function pickBank(id: BankId) {
    if (busy) return;
    chooseBank(id);
    setBank(id);
    setError(null);
  }

  async function run(kind: NonNullable<typeof busy>, act: () => Promise<void>) {
    if (busy) return;
    setBusy(kind);
    setError(null);
    try {
      await act();
    } catch (err) {
      setError(loginErrorText(err));
      setPassword("");
      setBusy(null);
    }
  }

  const enter = (profile: DemoProfile) => run(profile, () => loginDemo(profile));

  function submitPassword(e: FormEvent) {
    e.preventDefault();
    if (password) void run("password", () => loginPassword(login, password));
  }

  return (
    <main className="login">
      <div className="login__box">
        <p className="login__brand">
          <AssistantMark size={44} />
          <span className="login__product">{assistantName(face.id)}</span>
        </p>
        <h1 className="login__title">{t("login.title")}</h1>
        <p className="login__subtitle">{t("login.subtitle", { bank_name: bankName(bank) })}</p>

        {endReason === "expired" ? (
          <p className="notice notice--warn" role="status">
            {t("login.errors.session_expired")}
          </p>
        ) : null}
        {error ? (
          <p className="notice notice--danger" role="alert">
            {error}
          </p>
        ) : null}

        {site.public ? (
          <a className="login__staff login__back" href="/">
            ← {t("login.all_banks")}
          </a>
        ) : null}
        {twoBanks && !site.public ? (
          <section className="login__bank" aria-labelledby="bank-title">
            <h2 id="bank-title" className="login__demo-title">
              {t("login.bank_title")}
            </h2>
            <div className="segmented login__bank-switch" role="group" aria-label={t("login.bank_title")}>
              {(["a", "b"] as const).map((id) => (
                <button key={id} type="button" className="segmented__item" aria-pressed={bank === id} onClick={() => pickBank(id)} disabled={busy !== null}>
                  {bankName(id)}
                </button>
              ))}
            </div>
            <p className="login__hint">{t(bank === "b" ? "login.bank_hint_b" : "login.bank_hint")}</p>
          </section>
        ) : null}

        {site.public ? (
          <section className="login__ways" aria-label={t("login.ways_title")}>
            {way === "client" ? null : options?.guest.closed ? (
              <p className="login__closed" role="status">
                {t("login.guests_closed")}
              </p>
            ) : (
              <>
            {guest ? (
              <button type="button" className="button button--primary button--wide" aria-busy={busy === "resume"} disabled={busy !== null} onClick={() => run("resume", () => resumeGuest(bank))}>
                {t("login.guest_resume", { name: guest.client.short_name || guest.client.name })}
              </button>
            ) : null}
            {/* «Войти как» (запись 02.12 07:40, Г): как у банка из ТЗ — список клиентов, у посетителя своя копия данных */}
            <h2 className="login__demo-title">{t("login.as_title")}</h2>
            <ul className="login__others">
              {(options?.clients ?? []).map((c) => (
                <li key={c.login}>
                  <button
                    type="button"
                    className="login__client"
                    disabled={busy !== null || options?.guest.open === false}
                    aria-busy={busy === "guest" && picked === c.login}
                    onClick={() => {
                      setPicked(c.login);
                      void run("guest", () => loginGuest(c.login));
                    }}
                  >
                    <span className="login__client-name">{c.name}</span>
                    {c.about ? <span className="login__client-about">{c.about}</span> : null}
                  </button>
                </li>
              ))}
            </ul>
            <p className="login__hint">{t("login.as_hint")}</p>
              </>
            )}

            {options?.password ? (
              way === "client" ? (
                <form className="login__form" onSubmit={submitPassword}>
                  <ClientPick clients={options.clients} value={login} onPick={setLogin} />
                  <label className="login__field">
                    <span>{t("login.password_label")}</span>
                    <input type="password" autoComplete="current-password" maxLength={200} value={password} onChange={(e) => setPassword(e.target.value)} autoFocus />
                  </label>
                  <button type="submit" className="button button--primary button--wide" aria-busy={busy === "password"} disabled={busy !== null || !password}>
                    {t("login.submit")}
                  </button>
                </form>
              ) : (
                <button type="button" className="button button--secondary button--wide" disabled={busy !== null} onClick={() => setWay("client")}>
                  {t("login.client_button")}
                </button>
              )
            ) : null}
            {way === "client" ? (
              <button type="button" className="login__staff" onClick={() => setWay(null)}>
                {t("login.other_way")}
              </button>
            ) : site.staff ? (
              <a className="login__staff" href="/admin">
                {t("login.staff_button")}
              </a>
            ) : null}
          </section>
        ) : (
          <section className="login__demo" aria-labelledby="demo-title">
            <h2 id="demo-title" className="login__demo-title">
              {t("login.demo_title")}
            </h2>
            <div className="login__option">
              <button type="button" className="button button--primary button--wide" onClick={() => enter("main")} aria-busy={busy === "main"} disabled={busy !== null}>
                {t("login.demo_button")}
              </button>
              <p className="login__hint">{t("login.demo_hint")}</p>
            </div>
            {(options?.clients ?? []).length > 2 ? (
              <div className="login__option">
                <p className="login__hint">{t("login.demo_other_label")}</p>
                <ul className="login__others">
                  {(options?.clients ?? [])
                    .filter((c) => c.login !== "main")
                    .map((c) => (
                      <li key={c.login}>
                        <button type="button" className="login__client" disabled={busy !== null} aria-busy={busy === c.login} onClick={() => enter(c.login)}>
                          <span className="login__client-name">{c.name}</span>
                          {c.about ? <span className="login__client-about">{c.about}</span> : null}
                        </button>
                      </li>
                    ))}
                </ul>
              </div>
            ) : (
              <div className="login__option">
                <button type="button" className="button button--secondary button--wide" onClick={() => enter("second")} aria-busy={busy === "second"} disabled={busy !== null}>
                  {t("login.demo_second_button")}
                </button>
                <p className="login__hint">{t("login.demo_second_hint")}</p>
              </div>
            )}
          </section>
        )}

        <p className="login__note">
          <Icon name="shield" size={16} />
          {t(site.public ? "login.site_note" : "app.prototype_note")}
        </p>
      </div>
    </main>
  );
}
