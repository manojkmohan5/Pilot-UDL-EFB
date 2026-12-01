import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "framer-motion";
import { BrowserRouter, Route, Routes } from "react-router-dom";

import { RequireAuth } from "./auth";
import { Dashboard } from "./Dashboard";
import { usePageTitle } from "./pageTitle";
import { Shell } from "./Shell";
import AccountsRoutes from "../features/accounts";
import FormsRoutes from "../features/forms";
import IngestRoutes from "../features/ingest";
import LibraryRoutes from "../features/library";
import ReleaseRoutes from "../features/release";
import ReviewRoutes from "../features/review";

/** Shared data: screens refetch when you come back to them and every 30 seconds, so two
 * people see each other's changes without reloading. */
export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { staleTime: 15_000, refetchOnWindowFocus: true, refetchInterval: 30_000, retry: 1 },
    },
  });
}

/** Route prefixes are fixed here (TL). Each workstream adds pages inside its own folder. */
export function AppRoutes() {
  return (
    <RequireAuth>
      {(user) => (
        <Routes>
          <Route element={<Shell user={user} />}>
            <Route index element={<Dashboard />} />
            <Route path="upload/*" element={<IngestRoutes />} />
            <Route path="library/*" element={<LibraryRoutes />} />
            <Route path="organize/*" element={<LibraryRoutes />} />
            <Route path="search/*" element={<LibraryRoutes />} />
            <Route path="compare/*" element={<ReviewRoutes />} />
            <Route path="review/*" element={<ReviewRoutes />} />
            <Route path="releases/*" element={<ReleaseRoutes />} />
            <Route path="distribution/*" element={<ReleaseRoutes />} />
            <Route path="pickup/*" element={<ReleaseRoutes />} />
            <Route path="links/*" element={<ReleaseRoutes />} />
            <Route path="audit/*" element={<ReleaseRoutes />} />
            <Route path="doc/*" element={<ReleaseRoutes />} />
            <Route path="accounts/*" element={<AccountsRoutes />} />
            <Route path="forms/*" element={<FormsRoutes />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      )}
    </RequireAuth>
  );
}

function NotFound() {
  usePageTitle("Page not found");
  return (
    <div className="page">
      <h1>Page not found</h1>
      <p>There is nothing at this address. Use the navigation to get back.</p>
    </div>
  );
}

export function App({ queryClient = makeQueryClient() }: { queryClient?: QueryClient }) {
  return (
    <QueryClientProvider client={queryClient}>
      <MotionConfig reducedMotion="user">
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </MotionConfig>
    </QueryClientProvider>
  );
}
