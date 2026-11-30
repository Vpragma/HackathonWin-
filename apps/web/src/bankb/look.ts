// Чем один банк на экране отличается от другого (docs/21, часть 2, п. 3): свои названия разделов и свои страницы —
// по банку, в который вошёл человек; какие из разделов показать — по возможностям банка (src/bankCaps.ts).
// Оболочка помощника, разговор, темы и цвета — общие.
import { currentBank, type BankId } from "../bankChoice";
import { hasAny, type BankCapabilities } from "../bankCaps";
import type { IconName } from "../components/Icon";
import { t, type TextKey } from "../texts";

export interface Section {
  to: string;
  icon: IconName;
  label: TextKey;
  tone: string;
}

/** Раздел есть, если в банке есть хоть одна из этих возможностей. Нет в списке — есть всегда. */
const NEEDS: Record<string, readonly string[]> = {
  "/documents": ["payments"],
  "/statement": ["statements"],
  "/analytics": ["analytics"],
  "/products": ["cards", "tariff_plans", "deposits", "credits"],
  "/overdraft": ["overdraft"],
};

interface Look {
  /** Свои названия и порядок разделов; null — как в оболочке. */
  sections: Section[] | null;
  /** Откуда название документа: из общих текстов или из данных банка (document.title). */
  documentNames: "texts" | "bank";
}

const LOOKS: Record<BankId, Look> = {
  a: { sections: null, documentNames: "texts" },
  b: {
    sections: [
      { to: "/bank", icon: "wallet", label: "bankb.nav.account", tone: "cafe" },
      { to: "/documents", icon: "documents", label: "bankb.nav.orders", tone: "rent" },
      { to: "/statement", icon: "statement", label: "bankb.nav.movements", tone: "groceries" },
      { to: "/analytics", icon: "analytics", label: "bankb.nav.reports", tone: "travel" },
      { to: "/products", icon: "card", label: "bankb.nav.cards", tone: "salary" },
      { to: "/overdraft", icon: "cat-credit", label: "bankb.nav.overdraft", tone: "taxes" },
    ],
    documentNames: "bank",
  },
};

/** Разделы меню: имена — этого банка, состав — по его возможностям. */
export function sectionsOf(base: readonly Section[], caps: BankCapabilities | null, bank: BankId = currentBank()): Section[] {
  return (LOOKS[bank].sections ?? base).filter((s) => hasAny(caps, NEEDS[s.to]));
}

/** Есть ли раздел по этому адресу: прямая ссылка на то, чего в банке нет, ведёт на счёт. */
export function hasSection(caps: BankCapabilities | null, path: string): boolean {
  return hasAny(caps, NEEDS[path]);
}

/** Имя раздела в этом банке; своего нет — общее. */
export function sectionName(path: string, common: string): string {
  const own = LOOKS[currentBank()].sections?.find((s) => s.to === path);
  return own ? t(own.label) : common;
}

/** Название документа из данных банка, если этот банк называет документы сам; иначе — null, название из texts/. */
export function ownDocumentName(doc: { title?: string | null }, bank: BankId = currentBank()): string | null {
  return LOOKS[bank].documentNames === "bank" && doc.title ? doc.title : null;
}
