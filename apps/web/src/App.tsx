import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import type { ReactNode } from "react";
import type { Api } from "./api";
import { SessionProvider, useSession } from "./session/SessionProvider";
import { LoginScreen } from "./screens/LoginScreen";
import { HomeScreen } from "./screens/HomeScreen";
import { CapabilitiesScreen } from "./screens/CapabilitiesScreen";
import { DocumentScreen } from "./screens/DocumentScreen";
import { DocumentsScreen } from "./screens/ListScreens";
import { AnalyticsScreen } from "./money/AnalyticsScreen";
import { CardsScreen } from "./money/CardsScreen";
import { LoansScreen } from "./money/LoansScreen";
import { StatementScreen } from "./money/StatementScreen";
import { PassportScreen } from "./screens/PassportScreen";
import { PanelProvider } from "./service/ServicePanel";
import { Shell } from "./shell/Shell";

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
        <Route path="/" element={<HomeScreen />} />
        <Route path="/documents" element={<DocumentsScreen />} />
        <Route path="/statement" element={<StatementScreen />} />
        <Route path="/analytics" element={<AnalyticsScreen />} />
        <Route path="/cards" element={<CardsScreen />} />
        <Route path="/loans" element={<LoansScreen />} />
        <Route path="/capabilities" element={<CapabilitiesScreen />} />
        <Route path="/documents/:id/passport" element={<PassportScreen />} />
        <Route path="/documents/:id" element={<DocumentScreen />} />
      </Route>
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
