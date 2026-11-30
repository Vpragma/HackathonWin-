import { BrowserRouter, Navigate, Route, Routes, useLocation, useParams } from "react-router";
import { lazy, Suspense, type ReactNode } from "react";
import type { Api } from "./api";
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
import { useSite } from "./site/useSite";

/** Пульт банка — отдельная страница со своим входом; клиенту его код не загружается. */
const AdminApp = lazy(() => import("./admin/AdminApp"));

/** Табло стенда: дома — вошедшему в банк; на сайте по ссылке — сотруднику (проверяет сервис помощника). */
function StandRoute() {
  const { session } = useSession();
  const site = useSite();
  if (!site.public && !session) return <Navigate to="/login" replace />;
  return <StandBoard />;
}

/** Ссылка на карточку из бота и каналов: /sign/<номер> — это карточка документа. */
function CardRedirect() {
  const { id = "" } = useParams();
  return <Navigate to={`/documents/${encodeURIComponent(id)}`} replace />;
}

/** Без входа в банк нет ни главного экрана, ни чата. */
function RequireSession({ children }: { children: ReactNode }) {
  const { session } = useSession();
  const { pathname, search } = useLocation();
  // ссылка из Telegram не теряется: после входа человек попадает туда, куда шёл
  if (!session) return <Navigate to="/login" replace state={{ from: pathname + search }} />;
  return <>{children}</>;
}

function LoginRoute() {
  const { session } = useSession();
  const from = (useLocation().state as { from?: string } | null)?.from;
  if (session) return <Navigate to={from ?? "/"} replace />;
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
        <Route path="/sign/:id" element={<CardRedirect />} />
        <Route path="/bank" element={<BankScreen />} />
        <Route path="/products" element={<ProductsScreen />} />
        <Route path="/documents" element={<PaymentsScreen />} />
        <Route path="/statement" element={<StatementScreen />} />
        <Route path="/analytics" element={<AnalyticsScreen />} />
        <Route path="/cards" element={<Navigate to="/products?tab=cards" replace />} />
        <Route path="/loans" element={<Navigate to="/products?tab=credit" replace />} />
        <Route path="/capabilities" element={<CapabilitiesScreen />} />
        <Route path="/documents/:id/passport" element={<PassportScreen />} />
        <Route path="/documents/:id" element={<DocumentScreen />} />
      </Route>
      {/* табло стенда для жюри — на весь экран проектора, без колонки и вкладок (docs/15, раздел 1) */}
      <Route
        path="/stand"
        element={<StandRoute />}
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
