// WS4: publishing, distribution, the EFB pickup, deep links, audit. Mounted at /releases/*,
// /distribution/*, /pickup/*, /links/*, /audit/* and /doc/* (the deep-link entry) in App.tsx.
import type { ComponentType } from "react";
import { Link, Route, Routes, useLocation } from "react-router-dom";

import { usePageTitle } from "../../app/pageTitle";
import { AuditPage } from "./AuditPage";
import { DeepLinkPage } from "./DeepLinkPage";
import { DistributionPage } from "./DistributionPage";
import { LinksPage } from "./LinksPage";
import { PickupPage } from "./PickupPage";
import { ReleasesPage } from "./ReleasesPage";
import "./release.css";

const PAGES: Record<string, ComponentType> = {
  releases: ReleasesPage,
  distribution: DistributionPage,
  pickup: PickupPage,
  links: LinksPage,
  audit: AuditPage,
};

function NotFound() {
  usePageTitle("Page not found");
  return (
    <div className="page">
      <h1>Page not found</h1>
      <p>
        There is nothing at this address. A deep link has the form <span className="mono">/doc/FM-S100/node/fm100-p00673</span>;
        see <Link to="/links">Deep links</Link>.
      </p>
    </div>
  );
}

export default function ReleaseRoutes() {
  const section = useLocation().pathname.split("/")[1];
  const Page = PAGES[section];
  return (
    <Routes>
      {section === "doc" ? <Route path=":docId/node/:nodeId" element={<DeepLinkPage />} /> : Page && <Route index element={<Page />} />}
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
