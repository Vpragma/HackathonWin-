import { useEffect, useState } from "react";
import { useSession } from "../session/SessionProvider";
import { t } from "../texts";
import { useSite } from "./useSite";
import "./site.css";

const MODE_MS = 60_000;

/**
 * Строка в шапке сайта (docs/21, разделы 1.1 и 1.2): банк учебный, деньги и люди вымышлены. Здесь же — честно, если
 * модель сейчас не отвечает (например, выбран суточный потолок гостей) и помощник работает по встроенным правилам.
 */
export function SiteLine() {
  const site = useSite();
  const { api, session } = useSession();
  const [note, setNote] = useState<string | null>(null);
  const token = session?.access_token;
  useEffect(() => {
    if (!site.public || !token) return;
    let alive = true;
    const load = () =>
      api.agent
        .assistantMode(token)
        .then((m) => alive && setNote(m.rules_only ? (m.note ?? t("login.rules_only")) : null))
        .catch(() => undefined);
    void load();
    const timer = window.setInterval(load, MODE_MS);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [api, site.public, token]);
  if (!site.public) return null;
  return (
    <p className="site-line">
      {t("login.site_note")}
      {note ? <span className="site-line__mode"> {note}</span> : null}
    </p>
  );
}
