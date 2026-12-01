// Fillable forms sent to named recipients. Mounted at /forms/* in App.tsx.
import { Link, Route, Routes } from "react-router-dom";

import { usePageTitle } from "../../app/pageTitle";
import "./forms.css";
import { EditorPage } from "./EditorPage";
import { FillPage } from "./FillPage";
import { FormsPage, InboxPage } from "./FormsPage";
import { SubmissionPage } from "./SubmissionPage";

function NotFound() {
  usePageTitle("Page not found");
  return (
    <div className="page">
      <h1>Page not found</h1>
      <p>
        There is nothing at this address. The forms are at <Link to="/forms">/forms</Link>.
      </p>
    </div>
  );
}

export default function FormsRoutes() {
  return (
    <Routes>
      <Route index element={<FormsPage />} />
      <Route path="new" element={<EditorPage />} />
      <Route path="inbox" element={<InboxPage />} />
      <Route path="submissions/:id" element={<SubmissionPage />} />
      <Route path=":id" element={<FillPage />} />
      <Route path=":id/edit" element={<EditorPage />} />
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
