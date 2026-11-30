import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import { lazy, Suspense, type ReactNode } from "react";
import type { Api } from "./api";
import { BankPage } from "./bankb/pages";
import { SessionProvider, useSession } from "./session/SessionProvider";
import { LoginScreen } from "./screens/LoginScreen";
import { BankScreen } from "./v4/BankScreen";
import { AssistantHome } from "./v4/AssistantHome";
import { SignQueue } from "./v4/SignQueue";
import { ProductsScreen } from "./money/ProductsScreen";
import { CapabilitiesScreen } from "./screens/CapabilitiesScreen";
import { DocumentScreen } from "./screens/DocumentScreen";
import { PaymentsScreen } from "./v4/PaymentsScreen";
import { AnalyticsScreen } from "./money/AnalyticsScreen";
import { StatementScreen } from "./money/StatementScreen";
import { PassportScreen } from "./screens/PassportScreen";
import { PanelProvider } from "./service/ServicePanel";
import { Shell } from "./shell/Shell";
import { StandBoard } from "./screens/StandBoard";

/** Пульт банка — отдельная страница со своим входом; клиенту его код не загружается. */
const AdminApp = lazy(() => import("./admin/AdminApp"));
/** «Два банка — один помощник»: свои входы в оба банка, в обычную сессию вкладки они не попадают. */
const TwoBanksScreen = lazy(() => import("./twobanks/TwoBanksScreen"));

/** Без входа в банк нет ни главного экрана, ни чата. */
function RequireSession({ children }: { children: ReactNode }) {
  const { session } = useSession();
  if (!session) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

function LoginRoute() {
  const { session } = useSession();
  if (session) return <Navigate to="/" replace />;
  return <LoginScreen />;
}

/** Все разделы банка живут внутри каркаса: навигация, разговор с помощником и «телефон» — одни на всех. */
export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginRoute />} />
      <Route
        element={
          <RequireSession>
            <Shell />
          </RequireSession>
        }
      >
        <Route path="/" element={<AssistantHome />} />
        <Route path="/assistant" element={<AssistantHome />} />
        <Route path="/sign" element={<SignQueue />} />
        <Route path="/bank" element={<BankPage path="/bank"><BankScreen /></BankPage>} />
        <Route path="/products" element={<BankPage path="/products"><ProductsScreen /></BankPage>} />
        <Route path="/documents" element={<BankPage path="/documents"><PaymentsScreen /></BankPage>} />
        <Route path="/statement" element={<BankPage path="/statement"><StatementScreen /></BankPage>} />
        <Route path="/analytics" element={<BankPage path="/analytics"><AnalyticsScreen /></BankPage>} />
        <Route path="/overdraft" element={<BankPage path="/overdraft"><Navigate to="/bank" replace /></BankPage>} />
        <Route path="/cards" element={<Navigate to="/products?tab=cards" replace />} />
        <Route path="/loans" element={<Navigate to="/products?tab=credit" replace />} />
        <Route path="/capabilities" element={<CapabilitiesScreen />} />
        <Route path="/documents/:id/passport" element={<PassportScreen />} />
        <Route path="/documents/:id" element={<DocumentScreen />} />
      </Route>
      {/* табло стенда для жюри — на весь экран проектора, без колонки и вкладок (docs/15, раздел 1) */}
      <Route
        path="/stand"
        element={
          <RequireSession>
            <StandBoard />
          </RequireSession>
        }
      />
      <Route
        path="/two-banks"
        element={
          <Suspense fallback={null}>
            <TwoBanksScreen />
          </Suspense>
        }
      />
      {/* пульт банка: свой вход сотрудника, клиентский пропуск сюда не подходит (docs/20, часть 1) */}
      <Route
        path="/admin/*"
        element={
          <Suspense fallback={null}>
            <AdminApp />
          </Suspense>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export function App({ api }: { api: Api }) {
  return (
    <SessionProvider api={api}>
      <PanelProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </PanelProvider>
    </SessionProvider>
  );
}
