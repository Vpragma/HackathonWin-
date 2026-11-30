import type { ComponentType, ReactNode } from "react";
import { currentBank, type BankId } from "../bankChoice";
import { AccountScreen } from "./AccountScreen";
import "./bankb.css";
import { CardsScreen } from "./CardsScreen";
import { MovementsScreen } from "./MovementsScreen";
import { OrdersScreen } from "./OrdersScreen";
import { OverdraftScreen } from "./OverdraftScreen";
import { ReportsScreen } from "./ReportsScreen";

/** Свои страницы разделов; у банка их нет — общая страница этого адреса. */
const PAGES: Partial<Record<BankId, Record<string, ComponentType>>> = {
  b: {
    "/bank": AccountScreen,
    "/documents": OrdersScreen,
    "/statement": MovementsScreen,
    "/analytics": ReportsScreen,
    "/products": CardsScreen,
    "/overdraft": OverdraftScreen,
  },
};

/** Раздел банка, в который вошёл человек: своя страница или общая (`children`). */
export function BankPage({ path, children }: { path: string; children: ReactNode }) {
  const Own = PAGES[currentBank()]?.[path];
  return Own ? <Own /> : <>{children}</>;
}
