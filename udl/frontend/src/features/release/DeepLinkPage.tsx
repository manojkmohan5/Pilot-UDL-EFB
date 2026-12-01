/** /doc/:docId/node/:nodeId[?on=YYYY-MM-DD]: a deep link into United Document Library. Resolves it to the revision
 * in force and opens the reader there; says why when it cannot. */
import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { api } from "../../app/api";
import { usePageTitle } from "../../app/pageTitle";
import { releaseKeys } from "./queries";
import type { Resolution } from "./types";

export function DeepLinkPage() {
  const { docId = "", nodeId = "" } = useParams();
  const [params] = useSearchParams();
  const on = params.get("on") ?? "";
  const navigate = useNavigate();
  usePageTitle(`Open ${docId} ${nodeId}`);
  const resolved = useQuery({
    queryKey: releaseKeys.open(docId, nodeId, on),
    queryFn: ({ signal }) =>
      api<Resolution>(`/api/public/resolve/?${new URLSearchParams({ doc: docId, node: nodeId, ...(on ? { on } : {}) })}`, { signal }),
    retry: false,
    refetchInterval: false,
    gcTime: 0, // asked afresh on every visit: the revision in force may have changed since the last one
  });

  useEffect(() => {
    if (resolved.data) navigate(resolved.data.url, { replace: true }); // the link itself stays out of history
  }, [resolved.data, navigate]);

  return (
    <div className="page">
      <header className="page-head">
        <p className="eyebrow">Deep link</p>
        <h1>
          Open {docId} <span className="mono">{nodeId}</span>
        </h1>
      </header>
      {resolved.isError ? (
        <div className="panel panel-body rl-stack">
          <p role="alert">{resolved.error.message}</p>
          <p>
            Read <Link to={`/library/${encodeURIComponent(docId)}`}>{docId} in the library</Link>, or try the link on the{" "}
            <Link to="/links">Deep links</Link> page.
          </p>
        </div>
      ) : (
        <p role="status" className="muted">
          Finding {nodeId} in the revision of {docId} in force{on ? ` on ${on}` : ""}…
        </p>
      )}
    </div>
  );
}
