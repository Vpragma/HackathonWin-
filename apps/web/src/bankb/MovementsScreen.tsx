import { useMemo, useState, type FormEvent } from "react";
import { saveBlob } from "../api/money";
import { Icon } from "../components/Icon";
import { formatMoney } from "../format/money";
import { lastMonths } from "../money/num";
import { Loaded, Segmented } from "../money/parts";
import { useLoad } from "../money/useLoad";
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
  const { api, session } = useSession();
  const { overview } = useShell();
  const [months, setMonths] = useState<1 | 3 | 6 | 12>(3);
  const [direction, setDirection] = useState<Direction>("all");
  const [text, setText] = useState("");
  const [word, setWord] = useState("");
  const [fileState, setFileState] = useState<"idle" | "busy" | "error">("idle");
  const period = useMemo(() => lastMonths(months), [months]);
  const query = useMemo(() => ({ from: period.from, to: period.to, word: word || undefined, direction: direction === "all" ? undefined : direction }), [period, word, direction]);
  const account = overview.status === "ready" ? (overview.data.accounts.find((a) => a.account.is_default) ?? overview.data.accounts[0])?.account : undefined;
  const report = useLoad(async (bank, token) => (account ? bank.money.statement(token, account.id, query) : null), [account?.id, query]);

  function submit(e: FormEvent) {
    e.preventDefault();
    setWord(text.trim());
  }

  async function download(format: "pdf" | "csv") {
    if (!account || !session) return;
    setFileState("busy");
    try {
      saveBlob(await api.money.statementFile(session.access_token, account.id, query, format), `statement_${period.from.replaceAll("-", "")}_${period.to.replaceAll("-", "")}.${format}`);
      setFileState("idle");
    } catch {
      setFileState("error");
    }
  }

  return (
    <Page
      title={t("bankb.nav.movements")}
      aside={
        <Segmented<1 | 3 | 6 | 12>
          value={months}
          label={t("money.period_label")}
          onChange={setMonths}
          options={[
            { value: 1, label: t("money.period.m1") },
            { value: 3, label: t("money.period.m3") },
            { value: 6, label: t("money.period.m6") },
            { value: 12, label: t("money.period.m12") },
          ]}
        />
      }
    >
      <Loaded state={report.state} reload={report.reload}>
        {(st) =>
          st === null ? null : (
            <dl className="bb-strip" aria-label={t("money.statement.totals_label")}>
              <Figure label={t("bankb.movements.opening")} value={formatMoney(st.opening_balance, st.currency)} />
              <Figure label={t("bankb.movements.credit")} value={formatMoney(st.turnover_credit, st.currency, { showPlus: true })} dir="in" />
              <Figure label={t("bankb.movements.debit")} value={formatMoney(st.turnover_debit.startsWith("-") ? st.turnover_debit : `-${st.turnover_debit}`, st.currency)} />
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
