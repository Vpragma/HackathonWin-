import { Panel } from "../admin/ui";
import { t } from "../texts";

/** Ссылка из пульта банка на экран «Два банка»: вход сотрудника туда не идёт, экран входит в банки сам. */
export function TwoBanksLink() {
  return (
    <Panel title={t("twobanks.link")}>
      <p className="adm-muted">{t("twobanks.link_hint")}</p>
      <div className="adm-row">
        <a className="adm-btn" href="/two-banks" target="_blank" rel="noopener noreferrer">
          {t("twobanks.open")}
        </a>
      </div>
    </Panel>
  );
}
