import { useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { saveBlob } from "../api/money";
import { Icon } from "../components/Icon";
import { formatMoney } from "../format/money";
import { chooseAccount, FixedNote, hidden } from "../money/FixedNote";
import { lastMonths } from "../money/num";
import { readPreset, type Preset } from "../money/preset";
import { Loaded, Segmented } from "../money/parts";
import { useLoad } from "../money/useLoad";
import "../money/statement-note.css";
import { useSession } from "../session/SessionProvider";
import { useShell } from "../shell/ShellContext";
import { t } from "../texts";
import { Block, DayList, Page } from "./parts";

type Direction = "all" | "credit" | "debit";

/**
 * «Движение по счёту»: итог периода строкой «было — пришло — ушло — стало», ниже — дни с итогом каждого. Обороты и
 * остатки считает банк; файл выписки — с тем же отбором.
 */
export function MovementsScreen() {
  const [params] = useSearchParams();
  const preset = useMemo(() => readPreset(params), [params]);
  return <Movements key={params.toString()} preset={preset} />;
}

function Movements({ preset }: { preset: Preset | null }) {
  const { api, session } = useSession();
  const { overview } = useShell();
  const [months, setMonths] = useState<1 | 3 | 6 | 12>(3);
  const [fixed, setFixed] = useState(preset);
  const [direction, setDirection] = useState<Direction>(preset?.direction ?? "all");
  const [text, setText] = useState(preset?.word ?? "");
  const [word, setWord] = useState(preset?.word ?? "");
  const [fileState, setFileState] = useState<"idle" | "busy" | "error">("idle");
  const [saved, setSaved] = useState("");
  const period = useMemo(() => (fixed ? { from: fixed.from, to: fixed.to } : lastMonths(months)), [fixed, months]);
  const query = useMemo(
    () => ({ from: period.from, to: period.to, word: word || undefined, direction: direction === "all" ? undefined : direction, amount: fixed?.amount || undefined, payee: fixed?.payee || undefined, category: fixed?.category || undefined }),
    [period, word, direction, fixed],
  );
  const account = overview.status === "ready" ? chooseAccount(overview.data.accounts, fixed?.account)?.account : undefined;
  const report = useLoad(async (bank, token) => (account ? bank.money.statement(token, account.id, query) : null), [account?.id, query]);

  function submit(e: FormEvent) {
    e.preventDefault();
    setWord(text.trim());
  }

  async function download(format: "pdf" | "csv") {
    if (!account || !session) return;
    setFileState("busy");
    setSaved("");
    try {
      const name = `statement_${period.from.replaceAll("-", "")}_${period.to.replaceAll("-", "")}.${format}`;
      saveBlob(await api.money.statementFile(session.access_token, account.id, query, format), name);
      setSaved(name);
      setFileState("idle");
    } catch {
      setFileState("error");
    }
  }

  /** «Вся выписка» снимает всё, что отбирал ответ помощника: и период, и направление, и слово. */
  function showAll() {
    setFixed(null);
    setDirection("all");
    setText("");
    setWord("");
  }

  return (
    <Page
      title={t("bankb.nav.movements")}
      aside={
        <Segmented<0 | 1 | 3 | 6 | 12>
          value={fixed ? 0 : months}
          label={t("money.period_label")}
          onChange={(next) => {
            setFixed(null);
            if (next) setMonths(next);
          }}
          options={[
            { value: 1, label: t("money.period.m1") },
            { value: 3, label: t("money.period.m3") },
            { value: 6, label: t("money.period.m6") },
            { value: 12, label: t("money.period.m12") },
          ]}
        />
      }
    >
      {fixed ? <FixedNote preset={fixed} names={report.state.status === "ready" ? (report.state.data?.transactions ?? []) : []} direction={direction} word={word} onAll={showAll} /> : null}
      <Loaded state={report.state} reload={report.reload}>
        {(st) =>
          st === null ? null : (
            <dl className="bb-strip p7-scope" aria-label={t("money.statement.totals_label")}>
              <Figure label={t("bankb.movements.opening")} value={formatMoney(st.opening_balance, st.currency)} />
              <Figure
                label={t("bankb.movements.credit")}
                value={hidden("credit", direction) ? t("money.statement.not_shown") : formatMoney(st.turnover_credit, st.currency, { showPlus: true })}
                dir={hidden("credit", direction) ? undefined : "in"}
              />
              <Figure
                label={t("bankb.movements.debit")}
                value={hidden("debit", direction) ? t("money.statement.not_shown") : formatMoney(st.turnover_debit.startsWith("-") ? st.turnover_debit : `-${st.turnover_debit}`, st.currency)}
              />
              <Figure label={t("bankb.movements.closing")} value={formatMoney(st.closing_balance, st.currency)} main />
            </dl>
          )
        }
      </Loaded>

      <div className="bb-tools">
        <form className="bb-search" onSubmit={submit} role="search" aria-label={t("money.statement.filter_label")}>
          <Icon name="search" size={18} />
          <input className="bb-search__input" value={text} maxLength={80} placeholder={t("bankb.movements.search")} aria-label={t("money.statement.word_label")} onChange={(e) => setText(e.target.value)} />
          {word ? (
            <button
              type="button"
              className="bb-search__clear"
              aria-label={t("money.statement.reset")}
              onClick={() => {
                setText("");
                setWord("");
              }}
            >
              <Icon name="close" size={16} />
            </button>
          ) : null}
        </form>
        <Segmented<Direction>
          value={direction}
          label={t("money.statement.direction_label")}
          onChange={setDirection}
          options={[
            { value: "all", label: t("money.statement.direction.all") },
            { value: "credit", label: t("money.statement.direction.credit") },
            { value: "debit", label: t("money.statement.direction.debit") },
          ]}
        />
      </div>

      <Block
        title={t("bankb.movements.by_days")}
        aside={
          <span className="bb-files">
            {(["pdf", "csv"] as const).map((format) => (
              <button key={format} type="button" className="chip" disabled={fileState === "busy"} onClick={() => void download(format)}>
                <Icon name="download" size={16} />
                {t(format === "pdf" ? "money.statement.download_pdf" : "money.statement.download_csv")}
              </button>
            ))}
          </span>
        }
      >
        {fileState === "error" ? (
          <p className="bb-empty" role="alert">
            {t("money.file_error")}
          </p>
        ) : null}
        {saved ? (
          <p className="file-saved" role="status">
            {t("money.file_saved", { name: saved })}
          </p>
        ) : null}
        <Loaded state={report.state} reload={report.reload}>
          {(st) => (st === null ? null : <DayList items={newestFirst(st.transactions ?? [])} />)}
        </Loaded>
      </Block>
    </Page>
  );
}

/** Банк отдаёт выписку от старых к новым, заглушка — наоборот: на экране всегда сначала новые. */
export function newestFirst<T extends { booked_at: string }>(items: readonly T[]): T[] {
  const first = items[0]?.booked_at ?? "";
  const last = items[items.length - 1]?.booked_at ?? "";
  return first < last ? [...items].reverse() : [...items];
}

function Figure({ label, value, dir, main }: { label: string; value: string; dir?: "in"; main?: boolean }) {
  return (
    <div className="bb-strip__item" data-main={main ? "true" : undefined}>
      <dt>{label}</dt>
      <dd className="num" data-dir={dir}>
        {value}
      </dd>
    </div>
  );
}
