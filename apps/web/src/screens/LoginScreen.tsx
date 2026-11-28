import { useState } from "react";
import { ApiError, type DemoProfile } from "../api";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";

export function LoginScreen() {
  const { loginDemo, endReason } = useSession();
  const [busy, setBusy] = useState<DemoProfile | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function enter(profile: DemoProfile) {
    if (busy) return;
    setBusy(profile);
    setError(null);
    try {
      await loginDemo(profile);
    } catch (err) {
      setError(err instanceof ApiError && !err.isNetwork && err.status < 500 ? err.message || t("login.errors.bank_unavailable") : t("login.errors.bank_unavailable"));
      setBusy(null);
    }
  }

  return (
    <main className="login">
      <div className="login__box">
        <p className="login__bank">{t("app.bank_name")}</p>
        <h1 className="login__title">{t("login.title")}</h1>
        <p className="login__subtitle">{t("login.subtitle")}</p>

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

        <section className="login__demo" aria-labelledby="demo-title">
          <h2 id="demo-title" className="login__demo-title">
            {t("login.demo_title")}
          </h2>
          <div className="login__option">
            <button
              type="button"
              className="button button--primary button--wide"
              onClick={() => enter("main")}
              aria-busy={busy === "main"}
              disabled={busy !== null}
            >
              {t("login.demo_button")}
            </button>
            <p className="login__hint">{t("login.demo_hint")}</p>
          </div>
          <div className="login__option">
            <button
              type="button"
              className="button button--secondary button--wide"
              onClick={() => enter("second")}
              aria-busy={busy === "second"}
              disabled={busy !== null}
            >
              {t("login.demo_second_button")}
            </button>
            <p className="login__hint">{t("login.demo_second_hint")}</p>
          </div>
        </section>

        <p className="login__note">{t("app.prototype_note")}</p>
      </div>
    </main>
  );
}
