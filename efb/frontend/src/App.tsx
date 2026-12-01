import { FormPage, FormsListPage } from "./components/FormsPage";
import { useEffect } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { AnnotationProvider } from "./annotations/annotations";
import { DocumentLibrary } from "./components/DocumentLibrary";
import { NotFound } from "./components/NotFound";
import { AuthorPage } from "./components/AuthorPage";
import { ComparePage } from "./components/ComparePage";
import { OpenNodeRoute } from "./components/OpenNodeRoute";
import { Reader } from "./components/Reader";
import { SearchPage } from "./components/SearchPage";
import { AuditPage } from "./components/AuditPage";
import { SignInPage } from "./components/SignInPage";
import { AuthSignInPage } from "./auth/AuthSignInPage";
import { AuthBoundary } from "./auth/AuthBoundary";
import { AUTH_ENABLED } from "./auth/runtime";
import { startAnnotationSync } from "./utils/annotationStore";
import { startAuditSync } from "./utils/auditLog";
import { startOfflineSync } from "./offline/offlinePackages";
import { DATA_SOURCE } from "./config/dataSource";

export function AppRoutes() {
  return (
    <AnnotationProvider>
      <AuthBoundary><Routes>
        <Route path="/" element={<DocumentLibrary />} />
        <Route path="/open" element={<OpenNodeRoute />} />
        <Route path="/compare/:docId" element={<ComparePage />} />
        <Route path="/search" element={<SearchPage />} />
        <Route path="/forms" element={<FormsListPage />} />
        <Route path="/forms/:formId" element={<FormPage />} />
        <Route path="/author/:docId" element={<AuthorPage />} />
        <Route path="/audit" element={<AuditPage />} />
        <Route path="/reader/:docId/:revision" element={<Reader />} />
        <Route path="/sign-in" element={AUTH_ENABLED ? <AuthSignInPage /> : <SignInPage />} />
        <Route path="*" element={<NotFound />} />
      </Routes></AuthBoundary>
    </AnnotationProvider>
  );
}

function App() {
  useEffect(() => {
    const stopAudit = startAuditSync();
    const stopAnnotations = startAnnotationSync();
    // Saved manuals come from the API; the mock library has nothing to save.
    const stopOffline = DATA_SOURCE === "api" ? startOfflineSync() : () => undefined;
    return () => {
      stopAudit();
      stopAnnotations();
      stopOffline();
    };
  }, []);
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  );
}

export default App;
