// WS3: compare and review. Mounted at /compare/* and /review/*.
import { Link, Route, Routes, useLocation } from "react-router-dom";

import { ComparePage } from "./ComparePage";
import { usePageTitle } from "../../app/pageTitle";
import { ReviewPage } from "./ReviewPage";
import { ReviewQueuePage } from "./ReviewQueuePage";
import "./review.css";

function NotFound() {
  usePageTitle("Page not found");
  return (
    <div className="page">
      <h1>Page not found</h1>
      <p>
        There is no review page at this address. Open a revision from the <Link to="/review">review queue</Link>.
      </p>
    </div>
  );
}

export default function ReviewRoutes() {
  const { pathname } = useLocation();
  if (pathname.startsWith("/compare")) {
    return (
      <Routes>
        <Route path="*" element={<ComparePage />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route index element={<ReviewQueuePage />} />
      <Route path=":revId" element={<ReviewPage />} />
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
