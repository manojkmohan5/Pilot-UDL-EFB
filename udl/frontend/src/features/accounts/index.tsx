// The super admin's pages. Mounted at /accounts/* in App.tsx.
import { Link, Route, Routes } from "react-router-dom";

import { usePageTitle } from "../../app/pageTitle";
import { AccountsPage } from "./AccountsPage";

function NotFound() {
  usePageTitle("Page not found");
  return (
    <div className="page">
      <h1>Page not found</h1>
      <p>
        There is nothing at this address. Accounts and access is at <Link to="/accounts">/accounts</Link>.
      </p>
    </div>
  );
}

export default function AccountsRoutes() {
  return (
    <Routes>
      <Route index element={<AccountsPage />} />
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
