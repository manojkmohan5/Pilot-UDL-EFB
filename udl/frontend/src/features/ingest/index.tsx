// WS1: upload and checks. Mounted at /upload/* in app/App.tsx.
import { Link, Route, Routes } from "react-router-dom";

import { usePageTitle } from "../../app/pageTitle";
import { UploadPage } from "./UploadPage";

function NotFound() {
  usePageTitle("Page not found");
  return (
    <div className="page">
      <h1>Page not found</h1>
      <p>
        There is nothing at this address. Upload files on the <Link to="/upload">Upload</Link> page.
      </p>
    </div>
  );
}

export default function IngestRoutes() {
  return (
    <Routes>
      <Route index element={<UploadPage />} />
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
