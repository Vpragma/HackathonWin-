import type { ReactNode } from "react";
import type { ClientProfile } from "../contracts/bank";
import { t } from "../texts";
import { BankText } from "./BankText";

export function AppHeader({ client, onLogout, extra }: { client: ClientProfile; onLogout: () => void; extra?: ReactNode }) {
  return (
    <header className="app-header">
      <div className="app-header__bank">{t("app.bank_name")}</div>
      <div className="app-header__client">
        <span className="visually-hidden">{t("home.client_label")}: </span>
        <BankText className="app-header__client-name" value={client.short_name} />
        <span className="app-header__client-unp num">{t("home.client_unp", { unp: client.unp })}</span>
      </div>
      {extra}
      <button type="button" className="button button--text" onClick={onLogout}>
        {t("actions.logout")}
      </button>
    </header>
  );
}
