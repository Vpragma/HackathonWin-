import { useState } from "react";
import { ApiError, type DemoProfile } from "../api";
import { BankMark, Icon } from "../components/Icon";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";

/**
 * Что сказать человеку, если вход не удался. Текст банка (BankErrorBody.message) человеку как есть
 * не показывается (CONTRACTS.md, раздел 7) — он уходит только в консоль разработчика.
 */
export function loginErrorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.message) console.warn(`Вход: ${err.code} ${err.message}`);
    if (err.isNetwork || err.status >= 500) return t("login.errors.bank_unavailable");
    if (err.isUnauthorized) return t("login.errors.session_expired");
    return t("login.errors.demo_unavailable");
  }
  return t("login.errors.bank_unavailable");
}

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
      setError(loginErrorText(err));
      setBusy(null);
    }
  }

  return (
    <main className="login">
      <div className="login__box">
        <p className="login__brand">
          <BankMark size={40} />
        </p>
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

        <p className="login__note">
          <Icon name="shield" size={16} />
          {t("app.prototype_note")}
        </p>
      </div>
    </main>
  );
}
