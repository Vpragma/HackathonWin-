import { describe, expect, it } from "vitest";
import { tAgent } from "../texts";
import { humanBrief } from "../service/TracePanels";
import { spoken, statementLink } from "./ReadView";

// Находки живого проверяющего на телефоне (30.11, п. 1 и 4).
describe("фраза помощника над карточкой ответа", () => {
  it("первое предложение первой строки; числа-факты не режутся", () => {
    expect(spoken([[{ text: "Доступно " }, { text: "4 870,40 BYN", fact_id: "f1" }, { text: " на расчётном счёте. Ещё на депозите " }, { text: "5 000,00 BYN", fact_id: "f2" }]])).toEqual([
      [{ text: "Доступно " }, { text: "4 870,40 BYN", fact_id: "f1" }, { text: " на расчётном счёте." }],
    ]);
  });

  it("двоеточие и инициалы фразу не кончают", () => {
    expect(spoken([[{ text: "Последний платёж: ИП Ковалёв С. М., 800,00 BYN. Ещё два — в октябре." }]])).toEqual([[{ text: "Последний платёж: ИП Ковалёв С. М., 800,00 BYN." }]]);
  });

  it("служебная фраза пропускается: сама по себе она ничего не говорит", () => {
    const filler = tAgent("summary.answer_ready");
    expect(spoken([[{ text: `${filler} Операций за октябрь нет.` }]])).toEqual([[{ text: "Операций за октябрь нет." }]]);
    expect(spoken([[{ text: filler }], [{ text: "Операций нет." }]])).toEqual([[{ text: "Операций нет." }]]);
    expect(spoken([[{ text: filler }]])).toEqual([]);
  });
});

describe("журнал для человека", () => {
  it("служебные поля и JSON не показываются", () => {
    expect(humanBrief("id=acc_main_byn_g3, kind=current, is_default=True")).toBe("");
    expect(humanBrief('{"account_id": "acc_1"}')).toBe("");
  });

  it("имя операции — словами", () => {
    expect(humanBrief("вызовы: get_balances")).toBe(`вызовы: ${tAgent("operations.get_balances.title")}`);
    expect(humanBrief("справочник целиком, записей: 20")).toBe("справочник целиком, записей: 20");
    expect(humanBrief("[КОНТРАГЕНТ_1], 800,00 BYN")).toBe("[КОНТРАГЕНТ_1], 800,00 BYN");
  });
});

describe("файл подготовлен, а ссылки в ответе нет (п. 31)", () => {
  it("ведёт на «Операции» за тот же период; период не прочитался — без отбора", () => {
    expect(statementLink("с 01.11.2026 по 30.11.2026")).toBe("/statement?from=2026-11-01&to=2026-11-30");
    expect(statementLink("01.10.2026–31.10.2026")).toBe("/statement?from=2026-10-01&to=2026-10-31");
    expect(statementLink("за ноябрь")).toBe("/statement");
    expect(statementLink(null)).toBe("/statement");
  });
});
