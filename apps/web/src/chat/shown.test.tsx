import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { createApi } from "../api";
import type { AgentResponse } from "../contracts/agent_response";
import { SessionProvider } from "../session/SessionProvider";
import { t, tAgent } from "../texts";
import { shown, type ShownAnswer } from "./shown";
import { TurnView } from "./TurnView";
import type { ChatTurn } from "./useChat";

// Переписка на пульте — та, что видел клиент (круг 2 проверяющих, 48). Настоящий экран телефона и функция для пульта обязаны
// показывать одни и те же слова: каждый ответ рисуется здесь на самом деле и сверяется с тем, что увидит сотрудник.

const FACT = { id: "f1", label: "Доступно", value: "4 870,40", raw: "4870.40", unit: "BYN", kind: "money" } as const;
const SIX = Array.from({ length: 8 }, (_, i) => `№ ${i + 1} от 24.11.2026 на 410,00 BYN, срок 04.12.2026 — ООО «Поставщик ${i + 1}»`);
const CASES: Record<string, Partial<AgentResponse>> = {
  "короткий ответ": { kind: "answer", summary: "Операций за октябрь нет." },
  "ответ с числом": { kind: "answer", summary: "Доступно 4 870,40 BYN.", summary_parts: [{ text: "Доступно " }, { text: "4 870,40 BYN", fact_id: "f1" }, { text: "." }], facts: [FACT] as never },
  "длинный ответ": { kind: "answer", summary: "Заплатить можно до конца дня. ".repeat(12).trim() },
  "длинный ответ строками": { kind: "answer", summary: ["Нашёл неоплаченные счета: 8.", ...SIX].join("\n") },
  "карточка с данными": {
    kind: "answer", summary: "Доступно 4 870,40 BYN на расчётном счёте. Ещё на депозите 5 000,00 BYN.", facts: [FACT] as never,
    view: { headline_label: "Доступно", headline_fact_id: "f1", table_fact_ids: [] } as never,
  },
  "файлы и продолжение списка": { kind: "answer", summary: "Выписка за ноябрь. Операций: 56.", view: { headline_label: "", table_fact_ids: [], more_text: SIX } as never },
  "операции": { kind: "answer", summary: "Посмотрел выписку с 01.09.2026 по 01.12.2026. Подходящих операций: 4.", view: { headline_label: "", table_fact_ids: [], more_text: [1, 2, 3, 4].map((n) => `0${n}.11.2026 — списание 800,00 BYN: ООО «Поставщик ${n}», «аренда».`) } as never },
  "месяцы выписки": { kind: "answer", summary: "Выписка с 01.09.2026 по 01.12.2026: поступило 30,00 BYN, списано 0,00 BYN, операций — 3.\nСентябрь 2026 — поступлений: 1, на 10,00 BYN.", view: { headline_label: "", table_fact_ids: [], more_text: ["Октябрь 2026 — поступлений: 1, на 10,00 BYN.", "Ноябрь 2026 — поступлений: 1, на 10,00 BYN.", "Поступления были в каждом месяце периода."] } as never },
  "черновик": { kind: "confirmation_required", summary: "Подготовил платёж: ИП Ковалёв С. М., 800,00 BYN. На счёте останется 4 070,40 BYN.", pending_action: { document_id: "doc_57", document_number: "57", fingerprint: "f", card_url: "" } as never },
  "черновик остановлен": { kind: "confirmation_required", summary: "Похоже на обман. Позвоните в банк сами.", fraud: { level: 2, signals: [] } as never, pending_action: { document_id: "doc_57", document_number: "57", fingerprint: "f", card_url: "" } as never },
  "короткий отказ": { kind: "refusal", summary: "", refusal: { code: "out_of_scope", text: "Погоду не знаю." } as never },
  "длинный отказ": { kind: "refusal", summary: "", refusal: { code: "no_sign_without_human", text: `${tAgent("refuse.codes_revoked")} Пароль и коды из SMS в чат не пишите: мне они не нужны. Код подписи вводится только в карточке платежа.` } as never },
  "ошибка": { kind: "error", summary: "", error: { code: "BANK_UNAVAILABLE", what: "Банк не ответил.", why: "Связь с банком прервалась.", done: ["Черновик не создан."], next_text: "Повторите через минуту.", next: [{ id: "retry", label: "Повторить", payload: {} }] } as never },
  "не нашёл": { kind: "error", summary: "", error: { code: "NOT_FOUND", what: "Не нашёл такого получателя.", why: "", done: ["Искал в справочнике."], next_text: "Назовите УНП.", next: [] } as never },
  "вопрос из двух фраз, причина на листе": { kind: "clarification", summary: "Получателя вы не назвали. Кому платим?", clarification_reason: "Получателя вы не назвали, а угадывать я не буду.", options: [{ id: "o1", label: "ИП Гурко П. А.", payload: {} }] as never },
  "вопрос из двух фраз, причины нет": { kind: "clarification", summary: "Сумму вы не назвали. Сколько перевести?", options: [{ id: "o1", label: "100,00 BYN", payload: {} }] as never },
  "встречный ответ": { kind: "clarification", summary: "Сегодня вторник. Вернёмся к делу. Кому платим?", clarification_reason: "Получателя вы не назвали, а угадывать я не буду.", options: [{ id: "o1", label: "ИП Гурко П. А.", payload: {} }] as never },
  "вопрос с вариантами": { kind: "clarification", summary: "Кому платим?", options: [{ id: "o1", label: "ИП Гурко П. А.", payload: {} }, { id: "o2", label: "ООО «Нить-Связь»", payload: {} }] as never },
};

const answer = (a: Partial<AgentResponse>) => ({ trace_id: "tr_1", session_id: "ses_1", facts: [], ...a }) as AgentResponse;
/** Слова без пробелов и переносов: на экране строки — отдельные абзацы. */
const squeeze = (text: string) => text.replace(/[\s\u00a0]+/g, "");

function body(a: AgentResponse): HTMLElement {
  const turn: ChatTurn = { key: "a", text: "?", askedAt: "2026-11-30T21:30:00+03:00", plan: [], steps: [], phase: "done", recoverTries: 0, answer: a };
  const nothing = () => undefined;
  render(
    <SessionProvider api={createApi("mock")}>
      <MemoryRouter>
        <TurnView turn={turn} busy={false} onChoose={nothing} onAsk={nothing} onPrefill={nothing} onBankChanged={nothing} onRetry={nothing} />
      </MemoryRouter>
    </SessionProvider>,
  );
  return document.querySelector<HTMLElement>(".answer")!;
}

beforeEach(() => {
  sessionStorage.clear();
  vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener: () => undefined, removeEventListener: () => undefined }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("слова на пульте — те же, что на экране клиента", () => {
  it.each(Object.entries(CASES))("%s", (_name, over) => {
    const a = answer(over);
    const s = shown(a as ShownAnswer);
    const screenText = squeeze(body(a).textContent ?? "");
    expect(s.words).not.toBe("");
    for (const line of s.words.split("\n")) expect(screenText).toContain(squeeze(line));
    // того, что у сотрудника свёрнуто под «Подробнее», у клиента на экране нет
    const unseen = s.more.split("\n").filter((line) => line && !s.words.includes(line) && !squeeze(line).includes(squeeze(s.words)));
    for (const line of unseen) expect(screenText).not.toContain(squeeze(line));
    // всё остальное, что написал помощник, никуда не делось
    const all = [a.summary, a.refusal?.text ?? "", ...(a.view?.more_text ?? [])].join("");
    if (!a.error) for (const word of all.split(/[\s«».,:]+/).filter((w) => w.length > 5)) expect(`${s.words} ${s.more} ${s.inCard}`).toContain(word);
  });

  it("главное отказа видно сразу: код из чата погашен", () => {
    const s = shown(answer(CASES["длинный отказ"]) as ShownAnswer);
    expect(s.words).toContain(tAgent("refuse.codes_revoked").split(".")[0]);
    expect(s.more).toContain("Код подписи вводится");
  });

  it("кнопки названы теми же словами", () => {
    const a = answer(CASES["вопрос с вариантами"]);
    body(a);
    for (const name of shown(a as ShownAnswer).buttons) expect(screen.getByRole("button", { name: new RegExp(name.replace(/[.«»]/g, ".")) })).toBeInTheDocument();
    expect(shown(answer(CASES["ошибка"]) as ShownAnswer).buttons).toEqual(["Повторить"]);
    expect(shown(answer(CASES["короткий ответ"]) as ShownAnswer).buttons).toEqual([]);
  });

  it("в мессенджере «Подробнее» нет: ответ целиком", () => {
    const s = shown(answer(CASES["файлы и продолжение списка"]) as ShownAnswer, true);
    expect(s.more).toBe("");
    for (const line of SIX) expect(s.words).toContain(line);
    expect(shown(answer(CASES["длинный отказ"]) as ShownAnswer, true).words).toContain("Код подписи вводится");
  });

  it("стоп антимошенника: сверху «Остановил», слова помощника — под «Подробнее»", () => {
    const s = shown(answer(CASES["черновик остановлен"]) as ShownAnswer);
    expect(s.words).toBe(`${t("v6.fraud_lead", { doc_number: "57" }).split(":")[0]}.`);
    expect(s.more).toContain("Позвоните в банк сами");
  });
});
