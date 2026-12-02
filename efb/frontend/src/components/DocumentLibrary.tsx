import { AdminPortalReleases } from "./AdminPortalReleases";
import { AUTH_ENABLED } from '../auth/runtime';
import { readSession } from '../auth/session';
import { useEffect, useState } from "react";
import type { MouseEvent, ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { getDocumentLibrary } from "../data/mockData";
import { getDocumentLibraryFromApi, type ApiClientError } from "../api/client";
import { DATA_SOURCE } from "../config/dataSource";
import { ChecklistSection } from "./ChecklistSection";
import type { DocumentSummary } from "../types/api";
import { formatDate } from "../utils/formatDate";
import { ApiErrorState, EmptyState, LoadingState } from "./RequestStates";
import { RevisionSelector, RevisionStatusChip, revisionName } from "./RevisionSelector";
import { InfoIcon } from "./Icons";
import { LibraryHero, LibrarySummary } from "./LibraryHero";
import { TopBar } from "./TopBar";
import { UdlConnection } from "./UdlConnection";
import { OfflinePanel, SavedChip } from "../offline/OfflinePanel";

function DocumentRow({ document }: { document: DocumentSummary }) {
  const navigate = useNavigate();
  // Open on the revision in force, so "Open" never lands on a superseded one by default.
  const initialRevision =
    document.availableRevisions.find((revision) => revision.status === "current") ??
    document.availableRevisions[0];
  const [selectedRevision, setSelectedRevision] = useState(
    initialRevision?.revision,
  );
  const selected = document.availableRevisions.find(
    (revision) => revision.revision === selectedRevision,
  );

  if (!selected) {
    return (
      <tr>
        <td className="document-table__type">{document.docType}</td>
        <td>
          <h2>{document.id}</h2>
        </td>
        <td colSpan={5} role="status">No revisions are available.</td>
      </tr>
    );
  }

  const readerPath = `/reader/${encodeURIComponent(document.id)}/${selected.revision}`;
  // The whole row opens the reader; taps on the link or revision selector keep their own behaviour.
  const openFromRow = (event: MouseEvent<HTMLTableRowElement>) => {
    if ((event.target as HTMLElement).closest("a, select, label")) return;
    navigate(readerPath);
  };

  return (
    <tr className="document-table__row" onClick={openFromRow}>
      <td className="document-table__type">
        <span className={`doc-cover${selected.metadata.docType.length > 4 ? " doc-cover--long" : ""}`}>
          {selected.metadata.docType}
        </span>
      </td>
      <td>
        <h2>{selected.metadata.title}</h2>
        <p className="document-id">{document.id}</p>
      </td>
      <td className="document-table__revision">
        {document.availableRevisions.length > 1 ? (
          <RevisionSelector
            onChange={setSelectedRevision}
            revisions={document.availableRevisions}
            selectedRevision={selected.revision}
          />
        ) : (
          <span className="revision-name">{revisionName(selected)}</span>
        )}
      </td>
      <td>
        <time dateTime={selected.metadata.revisionDate}>
          {formatDate(selected.metadata.revisionDate)}
        </time>
      </td>
      <td>
        <time dateTime={selected.metadata.effectiveDate}>
          {formatDate(selected.metadata.effectiveDate)}
        </time>
      </td>
      <td>
        <RevisionStatusChip status={selected.status} />
        {DATA_SOURCE === "api" && <SavedChip docId={document.id} revision={selected.revision} />}
      </td>
      <td className="document-table__open">
        <Link
          aria-label={`Open ${selected.metadata.title}`}
          className="button button--primary"
          to={readerPath}
        >
          Open
        </Link>
      </td>
    </tr>
  );
}

function LibraryContent({ documents }: { documents: DocumentSummary[] }) {
  return (
    <>
    <LibrarySummary documents={documents} />
    <section className="document-list" aria-label="Available documents">
      <table className="document-table">
        <thead>
          <tr>
            <th colSpan={2} scope="col">Document</th>
            <th scope="col">Revision</th>
            <th scope="col">Revision date</th>
            <th scope="col">Effective date</th>
            <th scope="col">Status</th>
            <th scope="col"><span className="visually-hidden">Open</span></th>
          </tr>
        </thead>
        <tbody>
          {documents.map((document) => (
            <DocumentRow document={document} key={document.id} />
          ))}
        </tbody>
      </table>
    </section>
    <p className="library-footnote">
      <InfoIcon />
      New manuals appear here as soon as your operator publishes them.
    </p>
    </>
  );
}

function LibraryFrame({
  children,
  documents,
  checklists,
}: {
  children: ReactNode;
  documents?: DocumentSummary[];
  /** Shown first, above search and the manuals. */
  checklists?: ReactNode;
}) {
  // The classification most documents carry (a PDF-only document may have its own text here).
  const classifications = (documents ?? []).flatMap((document) =>
    document.availableRevisions.map((revision) => revision.metadata.classification),
  );
  const classification = classifications
    .slice()
    .sort((a, b) => classifications.filter((c) => c === b).length - classifications.filter((c) => c === a).length)[0];

  return (
    <main className="library-page">
      <TopBar title="Library">
        {AUTH_ENABLED && readSession() && DATA_SOURCE === "api" && <Link className="button button--secondary" to="/forms">Forms</Link>}
        {(!AUTH_ENABLED || !readSession()) && <Link className="button button--secondary" to="/sign-in">Sign in</Link>}
      </TopBar>
      <div className="library-body">
        <LibraryHero />
        {checklists}
        <header className="library-header">
          <p className="library-links">
            <Link to="/audit">Activity log</Link>
          </p>
          <form action="/search" className="search-form search-form--library" role="search">
            <label className="visually-hidden" htmlFor="library-search">Search published documents</label>
            <input
              autoComplete="off"
              enterKeyHint="search"
              id="library-search"
              maxLength={200}
              name="q"
              placeholder="Search all published documents"
              type="search"
            />
            <button className="button button--primary" type="submit">Search</button>
          </form>
        </header>
        {children}
      </div>
      <footer className="status-bar library-status">
        <span>
          Library{documents ? ` · ${documents.length} ${documents.length === 1 ? "manual" : "manuals"}` : ""}
        </span>
        {classification && <span>{classification}</span>}
      </footer>
    </main>
  );
}

function MockDocumentLibrary() {
  const documents = getDocumentLibrary();

  return (
    <LibraryFrame documents={documents}>
      <LibraryContent documents={documents} />
      <p className="prototype-note">Prototype data from the provisional sample.</p>
    </LibraryFrame>
  );
}

export function ApiDocumentLibrary() {
  const [documents, setDocuments] = useState<DocumentSummary[]>();
  const [error, setError] = useState<ApiClientError>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setError(undefined);
    setDocuments(undefined);

    void getDocumentLibraryFromApi(controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      if (result.ok) {
        setDocuments(result.data.documents);
      } else {
        setError(result.error);
      }
    });

    return () => controller.abort();
  }, [attempt]);

  // New revisions arrived from United Document Library: reload the list in place, without the loading screen.
  const [arrivals, setArrivals] = useState(0);
  // The "New releases" list reloads when the connection check sees new events or packages (no loading screen).
  const [releaseChanges, setReleaseChanges] = useState(0);
  useEffect(() => {
    if (arrivals === 0) return;
    const controller = new AbortController();
    void getDocumentLibraryFromApi(controller.signal).then((result) => {
      if (!controller.signal.aborted && result.ok) setDocuments(result.data.documents);
    });
    return () => controller.abort();
  }, [arrivals]);

  if (error) {
    return (
      <LibraryFrame checklists={<ChecklistSection />}>
        <ApiErrorState error={error} onRetry={() => setAttempt((value) => value + 1)} />
      </LibraryFrame>
    );
  }

  if (!documents) {
    return (
      <LibraryFrame checklists={<ChecklistSection />}>
        <LoadingState label="Loading documents…" />
      </LibraryFrame>
    );
  }

  return (
    <LibraryFrame checklists={<ChecklistSection />} documents={documents}>
      {AUTH_ENABLED && <UdlConnection onChange={() => setReleaseChanges((value) => value + 1)} onInstalled={() => setArrivals((value) => value + 1)} />}
      {documents.length === 0 ? (
        <EmptyState message="No documents are available." />
      ) : (
        <LibraryContent documents={documents} />
      )}
      {AUTH_ENABLED && <AdminPortalReleases onInstalled={() => setAttempt((value) => value + 1)} refreshKey={releaseChanges} />}
      <OfflinePanel />
    </LibraryFrame>
  );
}

export function DocumentLibrary() {
  return DATA_SOURCE === "api" ? <ApiDocumentLibrary /> : <MockDocumentLibrary />;
}
