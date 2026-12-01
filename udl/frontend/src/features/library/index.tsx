// WS2: library, reader, organize, search. Mounted at /library/*, /organize/* and /search/*.
import { Route, Routes, useLocation } from "react-router-dom";

import { usePageTitle } from "../../app/pageTitle";

import { DocumentPage } from "./DocumentPage";
import { LibraryPage } from "./LibraryPage";
import { OrganizePage } from "./OrganizePage";
import { SearchPage } from "./SearchPage";
import "./library.css";

function NotFound() {
  usePageTitle("Page not found");
  return (
    <div className="page">
      <h1>Page not found</h1>
      <p>There is nothing at this address. Use the navigation to get back to the library.</p>
    </div>
  );
}

export default function LibraryRoutes() {
  const { pathname } = useLocation();
  if (pathname.startsWith("/organize")) return <OrganizePage />;
  if (pathname.startsWith("/search")) return <SearchPage />;
  return (
    <Routes>
      <Route index element={<LibraryPage />} />
      <Route path=":docId" element={<DocumentPage />} />
      <Route path=":docId/rev/:revId" element={<DocumentPage />} />
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
