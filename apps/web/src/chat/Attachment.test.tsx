import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { t } from "../texts";
import { ATTACH_ACCEPT, AttachButton, AttachmentChip, CHAT_ACCEPT, attachProblem, isSheet } from "./Attachment";

const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const file = (name: string, type: string, size = 2048) => ({ name, type, size });

describe("вложение: счёт или таблица", () => {
  it.each([
    ["ведомость.csv", "text/csv"],
    ["ведомость.CSV", "application/vnd.ms-excel"], // так CSV называет Windows с установленным Excel
    ["ведомость.csv", ""], // а так — без него
    ["ведомость.xlsx", XLSX],
    ["Выплаты за ноябрь.XLSX", ""],
  ])("таблицу узнаём по имени: %s (%s)", (name, type) => {
    expect(isSheet(file(name, type))).toBe(true);
    expect(attachProblem(file(name, type))).toBeNull();
  });

  it.each([
    ["ведомость.xlsm", "application/vnd.ms-excel.sheet.macroEnabled.12"],
    ["ведомость.xls", "application/vnd.ms-excel"],
    ["ведомость.csv.exe", "application/x-msdownload"],
    ["письмо.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
    ["архив.zip", "application/zip"],
  ])("чего прикрепить нельзя: %s", (name, type) => {
    expect(isSheet(file(name, type))).toBe(false);
    expect(attachProblem(file(name, type))).toBe("type");
  });

  it("таблица больше 2 МБ и пустая — своя подсказка; у счёта предел прежний, 8 МБ", () => {
    expect(attachProblem(file("в.csv", "text/csv", 2 * 1024 * 1024))).toBeNull();
    expect(attachProblem(file("в.csv", "text/csv", 2 * 1024 * 1024 + 1))).toBe("sheet_size");
    expect(attachProblem(file("в.xlsx", XLSX, 0))).toBe("sheet_size");
    expect(attachProblem(file("счёт.pdf", "application/pdf", 8 * 1024 * 1024))).toBeNull();
    expect(attachProblem(file("счёт.pdf", "application/pdf", 8 * 1024 * 1024 + 1))).toBe("size");
    expect(t("chat.attach.problem_sheet_size")).not.toBe("");
  });

  it("скрепка в чате предлагает и счёт, и таблицу; «Счёт по фото» — только счёт", () => {
    const { container } = render(<AttachButton onPick={vi.fn()} />);
    const accepts = [...container.querySelectorAll("input[type=file]")].map((x) => x.getAttribute("accept"));
    expect(accepts).toContain(CHAT_ACCEPT);
    expect(CHAT_ACCEPT.split(",")).toEqual(expect.arrayContaining([".csv", ".xlsx", "application/pdf", "image/png"]));
    expect(ATTACH_ACCEPT).not.toMatch(/csv|xls/);
  });

  it("плашка файла говорит «Таблица», а не «Фото»", () => {
    const { container } = render(<AttachmentChip file={file("ведомость.csv", "text/csv")} />);
    expect(screen.getByText(/Таблица · 2 КБ/)).toBeInTheDocument();
    expect(container.querySelector('[data-kind="sheet"]')).not.toBeNull();
  });
});
