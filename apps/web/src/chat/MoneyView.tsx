import { useState } from "react";
import { Link } from "react-router";
import type { AgentResponse, Fact } from "../contracts/agent_response";
import { isBankFileUrl, saveBlob } from "../api/money";
import { BankText } from "../components/BankText";
import { Icon } from "../components/Icon";
import { useNarrow } from "../components/useNarrow";
import { hasText, t } from "../texts";
import "../money/statement-note.css";
import { BarList, type BarRow } from "../money/charts";
import { useSession } from "../session/SessionProvider";
import type { CategoryKey } from "../format/category";
import { useSaid, useSayLabelled } from "./replyTo";

type View = NonNullable<AgentResponse["view"]>;

const CATEGORY_KEYS = new Set(["groceries", "cafe", "fuel", "transport", "travel", "telecom", "rent", "suppliers", "ads", "taxes", "salary", "fees", "cash", "credit", "other", "none"]);
const SCREENS = new Set(["/analytics", "/statement", "/cards", "/loans", "/sign"]);

const withUnit = (f: Fact) => `${f.value}${f.unit ? ` ${f.unit}` : ""}`;

/** Ответ «с картинкой»: у раскладки есть график, карточки, файлы или ссылка на экран банка. */
export function isRichView(view: AgentResponse["view"]): view is View {
  return Boolean(view && (view.chart || view.items?.length || view.files?.length || view.link_url || view.more_text?.length));
}

/**
 * График, карточки находок, файлы и ссылка на экран банка в ответе помощника (docs/10, раздел 2.6).
 * Своих чисел у раскладки нет (Р-48): каждое число — факт ответа; нажатие на столбец или сумму показывает,
 * откуда она. Кнопка действия отправляет фразу в чат — черновик готовит помощник, подписывает человек.
 */
export function MoneyView({ answer, activeFact, onFact, onAsk, disabled }: { answer: AgentResponse; activeFact: string | null; onFact: (id: string | null) => void; onAsk?: (text: string) => void; disabled?: boolean }) {
  const { api, session } = useSession();
  const [fileState, setFileState] = useState<{ busy: string | null; error: boolean; saved?: string }>({ busy: null, error: false });
  const said = useSaid();
  const sayLabelled = useSayLabelled();
  const narrow = useNarrow();
  const view = answer.view;
  if (!isRichView(view)) return null;
  // на телефоне продолжение списка — в листе ответа («Показать всё»): строками под ним список рвался посередине
  const more = narrow ? [] : (view.more_text ?? []);
  if (narrow && !(view.chart || view.items?.length || view.files?.length || view.link_url || view.note_text)) return null;
  const facts = new Map((answer.facts ?? []).map((f) => [f.id, f]));

  const rows: BarRow[] = (view.chart?.bars ?? []).flatMap((b) => {
    const fact = facts.get(b.fact_id);
    if (!fact) return [];
    const base = b.baseline_fact_id ? facts.get(b.baseline_fact_id) : undefined;
    const delta = b.delta_fact_id ? facts.get(b.delta_fact_id) : undefined;
    const sign = b.tone === "up" ? "+" : b.tone === "down" ? "−" : "";
    return [
      {
        key: b.fact_id,
        label: b.bar_label,
        value: fact.raw,
        valueText: withUnit(fact),
        cat: CATEGORY_KEYS.has(b.key) ? (b.key as CategoryKey) : undefined,
        tone: view.chart?.kind === "trend" ? b.tone : "neutral",
        baseline: base?.raw,
        baselineText: base ? t("money.analytics.usual", { amount: withUnit(base) }) : undefined,
        note: delta ? `${view.chart?.kind === "trend" ? sign : ""}${delta.value} %` : undefined,
      },
    ];
  });

  async function download(url: string, name: string) {
    if (!session || !isBankFileUrl(url)) return;
    setFileState({ busy: url, error: false });
    try {
      saveBlob(await api.money.file(session.access_token, url), name);
      setFileState({ busy: null, error: false, saved: name });
    } catch {
      setFileState({ busy: null, error: true });
    }
  }

  return (
    <div className="money-view p7">
      {rows.length ? (
        <figure className="money-view__chart">
          {view.chart?.title_text ? <figcaption className="money-view__caption">{view.chart.title_text}</figcaption> : null}
          <BarList rows={rows} label={view.chart?.title_text || t("money.view.chart_label")} selected={activeFact} onSelect={(id) => onFact(activeFact === id ? null : id)} />
        </figure>
      ) : null}

      {view.items?.length ? (
        <ul className="money-view__items">
          {view.items.map((item) => {
            const fact = item.fact_id ? facts.get(item.fact_id) : undefined;
            const details = (item.detail_fact_ids ?? []).map((id) => facts.get(id)).filter((f): f is Fact => Boolean(f));
            const amount = fact ? withUnit(fact) : "";
            const valueKey = `money.view.value.${item.kind ?? "plain"}`;
            return (
              <li key={item.key} className="finding">
                <div className="finding__head">
                  <h4 className="finding__title">
                    <BankText value={item.title_text} />
                  </h4>
                  {fact ? (
                    <button type="button" className="fact-link finding__amount num" aria-expanded={activeFact === fact.id} aria-label={`${fact.label}: ${amount}`} onClick={() => onFact(activeFact === fact.id ? null : fact.id)}>
                      {hasText(valueKey) ? t(valueKey, { amount }) : amount}
                    </button>
                  ) : null}
                </div>
                {item.note_text ? (
                  <p className="finding__note">
                    <BankText value={item.note_text} />
                  </p>
                ) : null}
                {details.length ? (
                  <details className="finding__details">
                    <summary>{t("money.view.details")}</summary>
                    <dl className="finding__facts">
                      {details.map((f) => (
                        <div key={f.id}>
                          <dt>
                            <BankText value={f.label} />
                          </dt>
                          <dd className="num">{withUnit(f)}</dd>
                        </div>
                      ))}
                    </dl>
                  </details>
                ) : null}
                {item.action_label && item.action_text && onAsk ? (
                  <button type="button" className="button button--secondary button--sm" disabled={disabled || said(item.action_text)} onClick={() => (sayLabelled ? sayLabelled(item.action_text ?? "", item.action_label ?? "") : onAsk(item.action_text ?? ""))}>
                    {item.action_label}
                  </button>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}

      {more.length ? (
        <ul className="money-view__list">
          {more.map((line, i) => (
            <li key={i}>
              <BankText value={line} />
            </li>
          ))}
        </ul>
      ) : null}

      {view.note_text ? <p className="money-view__note">{view.note_text}</p> : null}

      {view.files?.length || view.link_url ? (
        <div className="money-view__actions">
          {(view.files ?? [])
            .filter((f) => isBankFileUrl(f.file_url))
            .map((f) => (
              <button key={f.file_url} type="button" className="button button--secondary button--sm" disabled={fileState.busy !== null} onClick={() => void download(f.file_url, f.file_name)}>
                <Icon name="download" size={16} />
                {f.file_label}
              </button>
            ))}
          {view.link_url && SCREENS.has(view.link_url.split("?")[0]) ? (
            <Link className="button button--quiet button--sm" to={view.link_url}>
              {view.link_label || t("money.view.open")}
              <Icon name="chevron-right" size={16} />
            </Link>
          ) : null}
          {fileState.error ? (
            <span className="money-view__error" role="alert">
              {t("money.file_error")}
            </span>
          ) : null}
          {fileState.saved ? (
            <span className="file-saved" role="status">
              {t("money.file_saved", { name: fileState.saved })}
            </span>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
