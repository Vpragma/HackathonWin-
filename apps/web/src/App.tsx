import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import type { ReactNode } from "react";
import type { Api } from "./api";
import { SessionProvider, useSession } from "./session/SessionProvider";
import { LoginScreen } from "./screens/LoginScreen";
import { HomeScreen } from "./screens/HomeScreen";
import { DocumentScreen } from "./screens/DocumentScreen";
import { DocumentsScreen, StatementScreen } from "./screens/ListScreens";
import { PassportScreen } from "./screens/PassportScreen";
import { PanelProvider } from "./service/ServicePanel";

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

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginRoute />} />
      <Route
        path="/"
        element={
          <RequireSession>
            <HomeScreen />
          </RequireSession>
        }
      />
      <Route
        path="/documents"
        element={
          <RequireSession>
            <DocumentsScreen />
          </RequireSession>
        }
      />
      <Route
        path="/statement"
        element={
          <RequireSession>
            <StatementScreen />
          </RequireSession>
        }
      />
      <Route
        path="/documents/:id/passport"
        element={
          <RequireSession>
            <PassportScreen />
          </RequireSession>
        }
      />
      <Route
        path="/documents/:id"
        element={
          <RequireSession>
            <DocumentScreen />
          </RequireSession>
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
