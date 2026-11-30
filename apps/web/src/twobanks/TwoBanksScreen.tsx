import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { bankName } from "../bankChoice";
import { config } from "../config";
import { ThemeToggle } from "../shell/ThemeToggle";
import { t, tList } from "../texts";
import { BackToBank } from "../v4/BackToBank";
import { assistantName, useFace } from "../v4/face";
import { BankSign } from "../v7/marks";
import { Pen } from "../v7/Pen";
import { createHttpTwoBanks, type TwoBanksClient } from "./client";
import { differences } from "./differences";
import { Differences, Total } from "./DifferencesView";
import { createMockTwoBanks } from "./mock";
import { SidePanel } from "./SidePanel";
import "./twobanks.css";
import { BANKS, useTwoBanks } from "./useTwoBanks";
import type { Pick } from "./Wire";

type View = "answers" | "diff";

/**
 * «Два банка — один помощник» (docs/21, часть 2, п. 4): одна фраза уходит в оба банка; рядом два ответа и два документа,
 * под каждым — настоящий запрос и ответ в формате этого банка; таблица отличий и строка, посчитанная кодом. Подписи
 * здесь нет, пропуска живут в памяти страницы. Показ на проекторе: 1440×900 без прокрутки.
 */
export default function TwoBanksScreen({ client }: { client?: TwoBanksClient }) {
  const own = useMemo(() => client ?? (config.apiMode === "mock" ? createMockTwoBanks() : createHttpTwoBanks()), [client]);
  const { sides, state, caps, report, lost, asked, busy, ask, open } = useTwoBanks(own);
  const phrases = tList("twobanks.phrases");
  const [text, setText] = useState(phrases[0] ?? "");
  const [view, setView] = useState<View>("answers");
  const [pick, setPick] = useState<Pick | null>(null);
  const groups = useMemo(() => differences(caps.a, caps.b, report), [caps, report]);
  const started = BANKS.some((id) => state[id].phase !== "idle");

  useEffect(() => {
    const before = document.title;
    document.title = t("twobanks.title");
    return () => {
      document.title = before;
    };
  }, []);

  function send(phrase: string) {
    setText(phrase);
    setPick(null);
    setView("answers");
    void ask(phrase);
  }

  function show(next: View) {
    setView(next);
    if (next === "diff" && !(caps.a && caps.b)) void open();
  }

  return (
    <div className="tb" data-view={view}>
      <header className="tb-top">
        <BackToBank to="/" />
        <Link to="/" className="tb-top__brand" aria-label={t("twobanks.back")}>
          <Pen size={40} />
        </Link>
        <div className="tb-top__title">
          <h1>{t("twobanks.title")}</h1>
          <p>{t("twobanks.lead")}</p>
        </div>
        <div className="tb-tabs" role="tablist" aria-label={t("twobanks.title")}>
          {(["answers", "diff"] as const).map((v) => (
            <button key={v} type="button" role="tab" id={`tb-tab-${v}`} aria-controls={`tb-panel-${v}`} aria-selected={view === v} className="tb-tabs__item" onClick={() => show(v)}>
              {t(`twobanks.tabs.${v}`)}
            </button>
          ))}
        </div>
        <ThemeToggle compact />
      </header>

      <main className="tb-main">
        {view === "answers" ? (
          <div className="tb-panel" role="tabpanel" id="tb-panel-answers" aria-labelledby="tb-tab-answers">
            <form
              className="tb-ask"
              onSubmit={(e: FormEvent) => {
                e.preventDefault();
                send(text);
              }}
            >
              <label className="tb-ask__field">
                <span className="visually-hidden">{t("twobanks.ask_label")}</span>
                <input className="tb-ask__input" value={text} maxLength={300} placeholder={t("twobanks.ask_label")} onChange={(e) => setText(e.target.value)} />
              </label>
              <button type="submit" className="button button--primary tb-ask__send" disabled={busy || !text.trim()} aria-busy={busy}>
                {t("twobanks.show")}
              </button>
              <ul className="tb-phrases" aria-label={t("twobanks.phrases_label")} data-scroll-x>
                {phrases.map((p) => (
                  <li key={p}>
                    <button type="button" className="chip" disabled={busy} aria-pressed={asked === p} onClick={() => send(p)}>
                      {p}
                    </button>
                  </li>
                ))}
              </ul>
            </form>
            {started ? (
              <div className="tb-sides">
                {BANKS.map((id) => (
                  <SidePanel key={id} bank={id} side={sides[id]} state={state[id]} known={report?.banks.find((b) => b.id === id)?.api} pick={pick} onPick={setPick} />
                ))}
              </div>
            ) : (
              <Intro />
            )}
          </div>
        ) : (
          <div className="tb-panel" role="tabpanel" id="tb-panel-diff" aria-labelledby="tb-tab-diff">
            <Differences groups={groups} report={report} failed={lost} onRetry={() => void open()} />
          </div>
        )}
      </main>

      {report ? <Total report={report} /> : null}
    </div>
  );
}

/** До первой фразы: кто с кем соединён и что сейчас будет. */
function Intro() {
  const face = useFace();
  return (
    <section className="tb-intro p7-scope" aria-label={t("twobanks.title")}>
      <div className="tb-intro__marks" aria-hidden="true">
        <span className="tb-sign" data-bank="a">
          <BankSign bank="a" size={52} />
        </span>
        <span className="tb-intro__line" />
        <Pen size={104} />
        <span className="tb-intro__line" />
        <span className="tb-sign" data-bank="b">
          <BankSign bank="b" size={52} />
        </span>
      </div>
      <div className="tb-intro__names">
        <span>{bankName("a")}</span>
        <span>{assistantName(face.id)}</span>
        <span>{bankName("b")}</span>
      </div>
      <p className="tb-intro__text">{t("twobanks.intro")}</p>
    </section>
  );
}
