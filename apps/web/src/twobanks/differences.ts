// Таблица отличий двух банков (договор, раздел 8): формат — из отчёта помощника (/v1/banks/report), продукты, комиссия,
// пределы, обязательные поля, документы и номера — из возможностей самих банков. Руками не вписано ничего; одинаковое
// в таблицу не попадает.
import type { BankCapabilities, BankField } from "../bankCaps";
import { formatMoney } from "../format/money";
import { hasText, t } from "../texts";
import type { BanksReport } from "./types";

export type GroupKey = "format" | "products" | "fees" | "limits" | "fields" | "documents";

export interface Difference {
  what: string;
  a: string;
  b: string;
}

export interface DifferenceGroup {
  key: GroupKey;
  rows: Difference[];
}

const differs = (d: Difference): boolean => d.a !== d.b;
const union = (a: readonly string[], b: readonly string[]): string[] => [...new Set([...a, ...b])];

function products(a: BankCapabilities, b: BankCapabilities): Difference[] {
  const word = (caps: BankCapabilities, key: string) => t(caps.features.find((f) => f.key === key)?.available ? "twobanks.diff.yes" : "twobanks.diff.no");
  return union(a.features.map((f) => f.key), b.features.map((f) => f.key)).map((key) => ({
    what: [...a.features, ...b.features].find((f) => f.key === key)?.title ?? key,
    a: word(a, key),
    b: word(b, key),
  }));
}

const quoted = (title: string | undefined): string => /«[^»]+»/u.exec(title ?? "")?.[0] ?? "";

function fees(a: BankCapabilities, b: BankCapabilities): Difference[] {
  return union(a.fees.map((f) => f.code), b.fees.map((f) => f.code)).map((code) => {
    const [inA, inB] = [a, b].map((caps) => caps.fees.find((f) => f.code === code));
    // у банков свои пакеты («Старт», «Ворота»): имя — к числу своего банка, а не в общую подпись строки
    const named = inA && inB && quoted(inA.title) !== quoted(inB.title);
    const cell = (fee: typeof inA) => (fee ? (named && quoted(fee.title) ? `${quoted(fee.title)}: ${fee.text}` : fee.text) : t("twobanks.diff.no"));
    const title = inA?.title ?? inB?.title ?? code;
    return { what: named ? title.replace(/\s*«[^»]+»/u, "") : title, a: cell(inA), b: cell(inB) };
  });
}

function limits(a: BankCapabilities, b: BankCapabilities): Difference[] {
  const value = (caps: BankCapabilities, key: "single" | "daily" | "monthly") => {
    const amount = caps.limits[key];
    return amount ? formatMoney(amount, caps.limits.currency) : t("twobanks.diff.no_limit");
  };
  return (["single", "daily", "monthly"] as const).map((key) => ({ what: t(`bankb.limits.${key}`), a: value(a, key), b: value(b, key) }));
}

function fields(a: BankCapabilities, b: BankCapabilities): Difference[] {
  const rule = (f: BankField | undefined) => (f ? t("twobanks.diff.required", { count: String(f.choices.length) }) : t("twobanks.diff.not_required"));
  const all = [...a.required_fields, ...b.required_fields];
  return union(all.map((f) => f.field), []).map((field) => ({
    what: all.find((f) => f.field === field)?.title ?? field,
    a: rule(a.required_fields.find((f) => f.field === field)),
    b: rule(b.required_fields.find((f) => f.field === field)),
  }));
}

function documents(a: BankCapabilities, b: BankCapabilities): Difference[] {
  const rows = union(Object.keys(a.documents), Object.keys(b.documents)).map((type) => {
    const key = `twobanks.diff.documents.${type}`;
    return { what: hasText(key) ? t(key) : (a.documents[type] ?? b.documents[type]), a: a.documents[type] ?? t("twobanks.diff.no"), b: b.documents[type] ?? t("twobanks.diff.no") };
  });
  const number = (caps: BankCapabilities) => [caps.numbering.text, caps.numbering.example ? `№ ${caps.numbering.example}` : ""].filter(Boolean).join(": ");
  return [{ what: t("twobanks.diff.number"), a: number(a), b: number(b) }, ...rows];
}

/** Чем банки отличаются, по разделам. Пустых разделов нет. */
export function differences(a: BankCapabilities | null, b: BankCapabilities | null, report: BanksReport | null): DifferenceGroup[] {
  const groups: DifferenceGroup[] = [{ key: "format", rows: report?.format ?? [] }];
  if (a && b) {
    groups.push(
      { key: "products", rows: products(a, b) },
      { key: "fees", rows: fees(a, b) },
      { key: "limits", rows: limits(a, b) },
      { key: "fields", rows: fields(a, b) },
      { key: "documents", rows: documents(a, b) },
    );
  }
  return groups.map((g) => ({ ...g, rows: g.rows.filter(differs) })).filter((g) => g.rows.length > 0);
}

/** «1 строка, 2 строки, 5 строк»: слово по числу — ключ формы в texts/. */
export function plural(n: number): "one" | "few" | "many" {
  const n10 = n % 10;
  const n100 = n % 100;
  if (n10 === 1 && n100 !== 11) return "one";
  return n10 >= 2 && n10 <= 4 && (n100 < 12 || n100 > 14) ? "few" : "many";
}

/** Строка итога: числа — из отчёта помощника, он считает их по файлам. */
export function reportLine({ adapter, core, banks }: BanksReport): { adapter: string; core: string } {
  return {
    adapter: t("twobanks.report.adapter", {
      bank: (banks.find((x) => x.id === "b")?.name ?? "").replace(/^Банк /u, "Банка "),
      lines: t(`twobanks.report.lines.${plural(adapter.lines)}`, { count: String(adapter.lines) }),
      files: t(`twobanks.report.files.${plural(adapter.files)}`, { count: String(adapter.files) }),
    }),
    core: t("twobanks.report.core", { core_lines: t(`twobanks.report.core_lines.${plural(core.changed_lines)}`, { count: String(core.changed_lines) }) }),
  };
}
