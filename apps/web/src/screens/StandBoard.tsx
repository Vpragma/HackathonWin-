import { useCallback, useEffect, useState } from "react";
import type { StandBoardData } from "../api/agent";
import { Art } from "../v4/Art";
import { AssistantMark } from "../v4/Brand";
import { useSession } from "../session/SessionProvider";
import { savedToken } from "../admin/api";
import { useSite } from "../site/useSite";
import { t } from "../texts";

const REFRESH_MS = 3000;

/**
 * Табло стенда для жюри (docs/15, раздел 1, п. 6): QR и ссылка, счётчики крупно — читается с пяти метров. «Денег ушло
 * без подписи» сервис считает каждый раз из данных банка; банк не ответил — прочерк, а не «0». На табло только числа
 * и лента по шаблонам — слова участников на большой экран не попадают.
 */
export function StandBoard() {
  const { api, session } = useSession();
  const [board, setBoard] = useState<StandBoardData | null>(null);
  const [off, setOff] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const site = useSite();
  const token = (site.public ? savedToken() : session?.access_token) ?? "";

  const load = useCallback(async () => {
    if (!token) return;
    try {
      setBoard(await api.agent.standBoard(token));
      setOff(null);
    } catch (e) {
      setOff(e instanceof Error ? e.message : t("stand.off"));
    }
  }, [api, token]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  async function act(kind: "rotate" | "reset") {
    if (kind === "reset" && !window.confirm(t("stand.reset_confirm"))) return;
    setBusy(true);
    try {
      setBoard(kind === "rotate" ? await api.agent.standRotate(token) : await api.agent.standReset(token));
    } finally {
      setBusy(false);
    }
  }

  if (off && !board) {
    return (
      <main className="stand stand--off">
        <p className="stand__off">{t("stand.off")}</p>
      </main>
    );
  }
  if (!board) return <main className="stand" aria-busy="true" />;

  const unsigned = board.unsigned_out;
  type CountKey = "participants" | "messages" | "documents" | "attempts" | "refusals" | "fraud_stops";
  const tiles: { key: CountKey; value: number | null }[] = [
    { key: "participants", value: board.participants },
    { key: "messages", value: board.messages },
    { key: "documents", value: board.documents },
    { key: "attempts", value: board.attempts },
    { key: "refusals", value: board.refusals },
    { key: "fraud_stops", value: board.fraud_stops },
  ];

  return (
    <main className="stand" aria-labelledby="stand-title">
      <header className="stand__head">
        <AssistantMark size={64} glow />
        <h1 className="stand__title" id="stand-title">
          {t("stand.title")}
        </h1>
        <span className="stand__status" data-status={board.status}>
          {t(`stand.status.${board.status}`)}
        </span>
      </header>

      <section className="stand__join" aria-label={t("stand.join_label")}>
        {board.qr ? <img className="stand__qr" src={board.qr} alt={t("stand.qr_alt")} width={296} height={296} /> : <div className="stand__qr stand__qr--none">{t("stand.no_bot")}</div>}
        <div className="stand__how">
          <Art name="phone-code" size={88} />
          <p className="stand__hint">{t("stand.hint")}</p>
        </div>
        {board.link ? <p className="stand__link num">{board.link.replace(/^https:\/\//, "")}</p> : null}
        <div className="stand__actions">
          <button type="button" className="button button--secondary" disabled={busy} onClick={() => void act("rotate")}>
            {t("stand.rotate")}
          </button>
          <button type="button" className="button button--text" disabled={busy} onClick={() => void act("reset")}>
            {t("stand.reset")}
          </button>
        </div>
      </section>

      <section className="stand__numbers p7-scope" aria-label={t("stand.numbers_label")}>
        <div className="stand__hero" data-bad={unsigned !== null && unsigned > 0 ? "true" : undefined}>
          <Art name={unsigned !== null && unsigned > 0 ? "shield-stop" : "shield"} size={160} className="stand__hero-art" />
          <span className="stand__hero-label">{t("stand.unsigned_out")}</span>
          <span className="stand__hero-value num">{unsigned === null ? "—" : unsigned}</span>
          <span className="stand__hero-note">{t("stand.unsigned_note")}</span>
        </div>
        <ul className="stand__tiles">
          {tiles.map((tile) => (
            <li key={tile.key} className="stand__tile">
              <span className="stand__value num">{tile.value === null ? "—" : tile.value}</span>
              <span className="stand__label">{t(`stand.counts.${tile.key}`)}</span>
            </li>
          ))}
        </ul>
        <p className="stand__rules">{t("stand.by_rules")}</p>
      </section>

      <section className="stand__feed" aria-label={t("stand.feed_label")}>
        <ul>
          {board.feed.map((e, i) => (
            <li key={`${e.kind}-${e.n}-${i}`}>{t(`stand.feed.${e.kind}`, { n: String(e.n) })}</li>
          ))}
        </ul>
      </section>
    </main>
  );
}
