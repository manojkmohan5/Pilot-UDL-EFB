import { Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";
import {
  Link,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import {
  getDocumentLibraryFromApi,
  getNodeChangesFromApi,
  getRevisionNavigationFromApi,
  getTopicContentFromApi,
  type ApiClientError,
} from "../api/client";
import type {
  Chapter,
  DocumentRevision,
  NodeChangesResponse,
  RevisionNavigationResponse,
  TopicContentResponse,
} from "../types/api";
import { ContentBlocks } from "./ContentBlocks";
import { OnThisPage } from "./OnThisPage";
import { YourAnnotations } from "./YourAnnotations";
import { useAnnotations as useAnnotationStatuses } from "./Annotations";
import { displayNumber, Outline, topicTrail } from "./Outline";
import { ReaderLayout } from "./ReaderLayout";
import { ApiErrorState, EmptyState, LoadingState } from "./RequestStates";
import { RevisionAlert } from "./RevisionAlert";
import { RevisionSelector } from "./RevisionSelector";
import { TopicHeader } from "./TopicHeader";
import { recordAudit } from "../utils/auditLog";

const PdfPrintView = lazy(() => import("./PdfPrintView"));

type PageData =
  | { key: string; status: "loading" }
  | { key: string; status: "error"; error: ApiClientError }
  | {
      key: string;
      status: "ready";
      navigation: RevisionNavigationResponse;
      revisions: DocumentRevision[];
    };

type ChangesData =
  | { status: "none" }
  | { status: "loading" }
  | { status: "unavailable"; message: string }
  | { status: "ready"; changes: NodeChangesResponse };

type TopicData =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "error"; error: ApiClientError }
  | { status: "ready"; topic: TopicContentResponse["topic"] };

function errorResult(
  code: string,
  message: string,
  status = 404,
): ApiClientError {
  return { kind: "http", code, message, status };
}

function parseRevision(value: string): number | undefined {
  if (!/^(0|[1-9]\d*)$/.test(value)) return undefined;
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) ? parsed : undefined;
}

function firstTopic(chapters: Chapter[]): string | undefined {
  for (const chapter of chapters) {
    for (const section of chapter.sections) {
      if (section.topics[0]) return section.topics[0].id;
    }
  }
  return undefined;
}

function findTopicParents(chapters: Chapter[], topicId: string) {
  for (const chapter of chapters) {
    for (const section of chapter.sections) {
      if (section.topics.some((topic) => topic.id === topicId)) {
        return { chapterId: chapter.id, sectionId: section.id };
      }
    }
  }
  return undefined;
}

export function ApiReader() {
  const { docId = "", revision: revisionParam = "" } = useParams();
  const revision = parseRevision(revisionParam);
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  // Set when the reader was opened from a search result, so the pilot can
  // go back to the same results.
  const fromSearch =
    typeof (location.state as { fromSearch?: unknown } | null)?.fromSearch === "string"
      ? (location.state as { fromSearch: string }).fromSearch
      : undefined;
  const topicIdParam = searchParams.get("topicId") ?? undefined;
  const targetNodeId = searchParams.get("nodeId") ?? undefined;
  const targetTypeParam = searchParams.get("targetType") ?? undefined;
  const requestedChapterId = searchParams.get("chapterId") ?? undefined;
  const requestedSectionId = searchParams.get("sectionId") ?? undefined;
  const [retryPage, setRetryPage] = useState(0);
  const [retryTopic, setRetryTopic] = useState(0);
  const routeKey = `${docId}/${revisionParam}`;
  const [pageData, setPageData] = useState<PageData>({
    key: "",
    status: "loading",
  });
  const [topicData, setTopicData] = useState<TopicData>({ status: "idle" });
  const [selectedTopicId, setSelectedTopicId] = useState<string>();
  const [expandedChapters, setExpandedChapters] = useState<Set<string>>(
    new Set(),
  );
  const [expandedSections, setExpandedSections] = useState<Set<string>>(
    new Set(),
  );
  const [navigationOpen, setNavigationOpen] = useState(false);
  const [completedChecks, setCompletedChecks] = useState<Record<string, boolean>>({});
  const [highlightedTargetId, setHighlightedTargetId] = useState<string>();
  const [changesData, setChangesData] = useState<ChangesData>({ status: "none" });
  const [showChanges, setShowChanges] = useState(true);
  const [viewMode, setViewMode] = useState<"interactive" | "print">("interactive");

  useEffect(() => {
    if (!docId || revision === undefined) {
      setPageData({
        key: routeKey,
        status: "error",
        error: errorResult(
          "INVALID_REQUEST",
          "The document ID or revision in this URL is invalid.",
          400,
        ),
      });
      return;
    }

    const controller = new AbortController();
    setPageData({ key: routeKey, status: "loading" });
    setTopicData({ status: "idle" });
    setSelectedTopicId(undefined);

    void Promise.all([
      getDocumentLibraryFromApi(controller.signal),
      getRevisionNavigationFromApi(docId, revision, controller.signal),
    ]).then(([libraryResult, navigationResult]) => {
      if (controller.signal.aborted) return;
      if (!libraryResult.ok) {
        setPageData({ key: routeKey, status: "error", error: libraryResult.error });
        return;
      }
      if (!navigationResult.ok) {
        setPageData({ key: routeKey, status: "error", error: navigationResult.error });
        return;
      }

      const document = libraryResult.data.documents.find(
        (entry) => entry.id === docId,
      );
      const selectedRevision = document?.availableRevisions.find(
        (entry) => entry.revision === revision,
      );
      if (!document) {
        setPageData({
          key: routeKey,
          status: "error",
          error: errorResult("DOCUMENT_NOT_FOUND", "The document does not exist."),
        });
        return;
      }
      if (!selectedRevision) {
        setPageData({
          key: routeKey,
          status: "error",
          error: errorResult(
            "REVISION_NOT_FOUND",
            "The revision is not available for this document.",
          ),
        });
        return;
      }
      if (
        navigationResult.data.document.id !== docId ||
        navigationResult.data.version.revision !== revision
      ) {
        setPageData({
          key: routeKey,
          status: "error",
          error: errorResult(
            "INVALID_RESPONSE",
            "The API returned a different document revision than requested.",
            502,
          ),
        });
        return;
      }

      setPageData({
        key: routeKey,
        status: "ready",
        navigation: navigationResult.data,
        revisions: document.availableRevisions,
      });
    });

    return () => controller.abort();
  }, [docId, routeKey, revision, retryPage]);

  const navigation =
    pageData.key === routeKey && pageData.status === "ready"
      ? pageData.navigation
      : undefined;

  useEffect(() => {
    if (!navigation) return;
    // The topic was just picked in the contents (selectTopic); the outline is already right.
    if (topicIdParam && topicIdParam === selectedTopicId && !targetNodeId) return;
    const defaultTopicId = firstTopic(navigation.chapters);
    const nextTopicId = topicIdParam ?? defaultTopicId;

    const parents = nextTopicId
      ? findTopicParents(navigation.chapters, nextTopicId)
      : undefined;
    if (nextTopicId && !parents) {
      setSelectedTopicId(undefined);
      setTopicData({
        status: "error",
        error: errorResult(
          "NODE_NOT_FOUND",
          "The selected topic is not available in this document revision.",
        ),
      });
      return;
    }
    if (
      (requestedChapterId && parents?.chapterId !== requestedChapterId) ||
      (requestedSectionId && parents?.sectionId !== requestedSectionId) ||
      (targetTypeParam === "chapter" && targetNodeId !== requestedChapterId) ||
      (targetTypeParam === "section" && targetNodeId !== requestedSectionId) ||
      (targetTypeParam === "topic" && targetNodeId !== nextTopicId)
    ) {
      setSelectedTopicId(undefined);
      setTopicData({
        status: "error",
        error: errorResult(
          "INVALID_RESPONSE",
          "The resolved target does not match the selected outline location.",
          502,
        ),
      });
      return;
    }

    setSelectedTopicId(nextTopicId);
    const chapterId = requestedChapterId ?? parents?.chapterId;
    const sectionId = requestedSectionId ?? parents?.sectionId;
    setExpandedChapters(chapterId ? new Set([chapterId]) : new Set());
    setExpandedSections(sectionId ? new Set([sectionId]) : new Set());
    // Show the sidebar only when the link targets a chapter or section, which is highlighted there.
    // For anything else it would cover the content the link points at on narrow screens.
    setNavigationOpen(targetTypeParam === "chapter" || targetTypeParam === "section");
  }, [
    navigation,
    topicIdParam,
    requestedChapterId,
    requestedSectionId,
    targetNodeId,
    targetTypeParam,
  ]);

  useEffect(() => {
    if (!navigation || !selectedTopicId) return;
    const exists = findTopicParents(navigation.chapters, selectedTopicId);
    if (!exists) return;

    const controller = new AbortController();
    setTopicData({ status: "loading" });
    void getTopicContentFromApi(
      docId,
      navigation.version.revision,
      selectedTopicId,
      controller.signal,
    ).then((result) => {
      if (controller.signal.aborted) return;
      if (!result.ok) {
        setTopicData({ status: "error", error: result.error });
        return;
      }

      const topic = result.data.topic;
      if (
        result.data.document.id !== docId ||
        result.data.version.revision !== navigation.version.revision ||
        topic.id !== selectedTopicId ||
        topic.chapterId !== exists.chapterId ||
        topic.sectionId !== exists.sectionId
      ) {
        setTopicData({
          status: "error",
          error: errorResult(
            "INVALID_RESPONSE",
            "The API returned topic content that does not match the selected outline.",
            502,
          ),
        });
        return;
      }

      setTopicData({ status: "ready", topic });
    });

    return () => controller.abort();
  }, [docId, navigation, selectedTopicId, retryTopic]);

  // The server's check of where each annotated text sits in this revision (moved, changed, removed).
  const { statuses: annotationStatuses, checked: annotationsChecked } = useAnnotationStatuses(
    docId,
    pageData.status === "ready" ? pageData.navigation.version.revision : undefined,
  );

  // Audit: which revision and topic the person had open, and how they got there.
  const loggedView = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (pageData.status !== "ready" || topicData.status !== "ready") return;
    const key = `${docId}/${pageData.navigation.version.revision}/${topicData.topic.id}/${viewMode}`;
    if (loggedView.current === key) return;
    loggedView.current = key;
    const revision = pageData.navigation.version.revision;
    const status = pageData.revisions.find((entry) => entry.revision === revision)?.status;
    void recordAudit(viewMode === "print" ? "pdf.viewed" : "document.opened", {
      documentId: docId,
      revision,
      nodeId: topicData.topic.id,
      details: {
        topicNumber: topicData.topic.number,
        topicTitle: topicData.topic.title,
        revisionStatus: status,
        via: fromSearch ? "search" : targetNodeId ? "link" : "browse",
        ...(targetNodeId && targetNodeId !== topicData.topic.id ? { target: targetNodeId } : {}),
      },
    });
  }, [docId, pageData, topicData, viewMode, fromSearch, targetNodeId]);

  const previousRevision = useMemo(() => {
    if (pageData.status !== "ready" || revision === undefined) return undefined;
    const earlier = pageData.revisions
      .map((entry) => entry.revision)
      .filter((value) => value < revision);
    return earlier.length ? Math.max(...earlier) : undefined;
  }, [pageData, revision]);

  useEffect(() => {
    if (!navigation || !selectedTopicId) {
      setChangesData({ status: "none" });
      return;
    }
    // Pilots do not see superseded revisions in the library, but may still
    // compare with the one just before (backend/documents/access.py): leave
    // "from" out and the server picks the previous revision.
    const controller = new AbortController();
    setChangesData({ status: "loading" });
    void getNodeChangesFromApi(
      docId,
      selectedTopicId,
      previousRevision,
      navigation.version.revision,
      controller.signal,
    ).then((result) => {
      if (controller.signal.aborted) return;
      if (!result.ok && result.error.code === "NO_PREVIOUS_REVISION") {
        setChangesData({ status: "none" });
        return;
      }
      if (
        !result.ok ||
        result.data.topicId !== selectedTopicId ||
        result.data.toRevision !== navigation.version.revision
      ) {
        setChangesData({
          status: "unavailable",
          message: "Changes since the previous revision could not be loaded.",
        });
        return;
      }
      setChangesData({ status: "ready", changes: result.data });
    });
    return () => controller.abort();
  }, [docId, navigation, selectedTopicId, previousRevision]);

  useEffect(() => {
    if (pageData.status !== "ready" || topicData.status !== "ready" || !targetNodeId) {
      return;
    }
    const targetElement = document.getElementById(targetNodeId);
    if (!targetElement) return;

    if (typeof targetElement.scrollIntoView === "function") {
      targetElement.scrollIntoView({ behavior: "auto", block: "center" });
    }
    setHighlightedTargetId(targetNodeId);
    const timeout = window.setTimeout(
      () => setHighlightedTargetId(undefined),
      2200,
    );
    return () => window.clearTimeout(timeout);
  }, [
    pageData.status,
    topicData,
    targetNodeId,
    expandedChapters,
    expandedSections,
  ]);

  const selectedOutlineTopic = useMemo(() => {
    if (!navigation || !selectedTopicId) return undefined;
    return navigation.chapters
      .flatMap((chapter) => chapter.sections)
      .flatMap((section) => section.topics)
      .find((topic) => topic.id === selectedTopicId);
  }, [navigation, selectedTopicId]);

  const toggle = (set: Set<string>, id: string, update: (next: Set<string>) => void) => {
    const next = new Set(set);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    update(next);
  };

  const selectTopic = (id: string) => {
    setSelectedTopicId(id);
    setTopicData({ status: "loading" });
    // Keep the topic in the address, so a reload or a shared link opens the same topic.
    setSearchParams({ topicId: id }, { state: location.state });
    setHighlightedTargetId(undefined);
    setNavigationOpen(false);
  };

  const toggleCheck = (id: string) => {
    setCompletedChecks((previous) => ({ ...previous, [id]: !previous[id] }));
  };

  const resetChecks = (checkIds: string[]) => {
    setCompletedChecks((previous) => {
      const next = { ...previous };
      for (const id of checkIds) delete next[id];
      return next;
    });
  };

  if (pageData.key !== routeKey || pageData.status === "loading") {
    return <LoadingState label="Loading document navigation…" />;
  }
  if (pageData.status === "error") {
    return (
      <main className="reader-error">
        <Link className="button button--secondary" to="/">Back to library</Link>
        <h1>Document unavailable</h1>
        <ApiErrorState
          error={pageData.error}
          onRetry={() => setRetryPage((value) => value + 1)}
        />
      </main>
    );
  }

  if (
    pageData.navigation.chapters.length === 0 ||
    !firstTopic(pageData.navigation.chapters)
  ) {
    return (
      <main className="reader-error">
        <Link className="button button--secondary" to="/">Back to library</Link>
        <h1>Document unavailable</h1>
        <EmptyState message="No navigation is available for this revision." />
      </main>
    );
  }

  const metadata = pageData.navigation.version.metadata;
  const changes = changesData.status === "ready" ? changesData.changes : undefined;
  const targetIsOutlineNode = pageData.navigation.chapters.some(
    (chapter) =>
      chapter.id === targetNodeId ||
      chapter.sections.some((section) => section.id === targetNodeId),
  );
  const isChapterOrSectionTarget =
    targetIsOutlineNode &&
    Boolean(requestedChapterId || requestedSectionId);

  // The loaded topic once it is ready; until then, the entry selected in the outline.
  const headingTopic =
    topicData.status === "ready" ? topicData.topic : selectedOutlineTopic;

  return (
    <ReaderLayout
      actions={
        <>
          {fromSearch ? (
            <Link className="button button--secondary" to={fromSearch}>Back to search results</Link>
          ) : (
            <Link className="button button--secondary" to="/">Back to library</Link>
          )}
          <Link className="button button--secondary" to="/search">Search</Link>
          {metadata.source !== "pdf-only" && (
            <Link
              className="button button--secondary"
              to={`/author/${encodeURIComponent(docId)}${selectedTopicId ? `?topicId=${encodeURIComponent(selectedTopicId)}` : ""}`}
            >
              Edit
            </Link>
          )}
        </>
      }
      aside={
        <>
          <OnThisPage blocks={topicData.status === "ready" ? topicData.topic.blocks : []} />
          <YourAnnotations
            docId={docId}
            offline={annotationsChecked === "offline"}
            revision={pageData.navigation.version.revision}
            statuses={annotationStatuses}
            topic={selectedOutlineTopic}
          />
          <RevisionRail
            changesData={changesData}
            docId={docId}
            approximate={metadata.source === "pdf-only"}
            onToggleChanges={() => setShowChanges((value) => !value)}
            placement="panel"
            previousRevision={changesData.status === "ready" ? changesData.changes.fromRevision : previousRevision}
            revision={pageData.navigation.version.revision}
            showChanges={showChanges}
          />
        </>
      }
      breadcrumbs={[
        pageData.navigation.document.docType,
        ...topicTrail(pageData.navigation.chapters, selectedTopicId),
      ]}
      detail={`${docId} · Revision ${pageData.navigation.version.revision}`}
      navigationOpen={navigationOpen}
      onNavigationOpenChange={setNavigationOpen}
      outline={
        <Outline
          activeTopicId={selectedTopicId ?? ""}
          chapters={pageData.navigation.chapters}
          expandedChapters={expandedChapters}
          expandedSections={expandedSections}
          onSelectTopic={selectTopic}
          onToggleChapter={(id) =>
            toggle(expandedChapters, id, setExpandedChapters)
          }
          onToggleSection={(id) =>
            toggle(expandedSections, id, setExpandedSections)
          }
          targetId={highlightedTargetId}
        />
      }
      status={{
        number: headingTopic?.number,
        location: topicTrail(pageData.navigation.chapters, selectedTopicId).slice(1).join(" — "),
        classification: metadata.classification,
        revision: pageData.navigation.version.revision,
        effectiveDate: metadata.effectiveDate,
      }}
      title={metadata.title}
    >
      <RevisionAlert
        docId={docId}
        revision={pageData.navigation.version.revision}
        revisions={pageData.revisions}
      />
      <TopicHeader
        ssi={topicData.status === "ready" && topicData.topic.ssi === true}
        effectiveDate={metadata.effectiveDate}
        id={headingTopic === selectedOutlineTopic ? undefined : headingTopic?.id}
        number={headingTopic && displayNumber(headingTopic.number, headingTopic.title)}
        revisionDate={metadata.revisionDate}
        revisionSelector={
          <RevisionSelector
            onChange={(nextRevision) =>
              navigate(`/reader/${encodeURIComponent(docId)}/${nextRevision}`)
            }
            revisions={pageData.revisions}
            selectedRevision={pageData.navigation.version.revision}
          />
        }
        targeted={
          topicData.status === "ready" &&
          highlightedTargetId === topicData.topic.id
        }
        status={pageData.revisions.find((entry) => entry.revision === pageData.navigation.version.revision)?.status}
        title={headingTopic?.title ?? metadata.title}
      >
        {showChanges && changes && changes.status.includes("moved") && changes.previous && (
          <p className="topic-change-note topic-change-note--moved">
            Moved in this revision from {changes.previous.number} (
            {changes.previous.section.number} {changes.previous.section.title}).
          </p>
        )}
        {showChanges && changes && changes.status.includes("added") && (
          <p className="topic-change-note topic-change-note--added">
            New topic in Revision {changes.toRevision}.
          </p>
        )}
        {/* MEL items are not sent by the API yet, so say so instead of leaving them out silently. */}
        {metadata.docType === "MEL" && viewMode === "interactive" && (
          <p className="content-gap-note" role="note">
            The MEL item for this topic (category, number installed, number required and remarks)
            is not shown here yet. Open Print view (PDF) to see it.
          </p>
        )}
        {targetNodeId && !isChapterOrSectionTarget && topicData.status === "ready" &&
          targetNodeId !== topicData.topic.id &&
          !topicData.topic.blocks.some(
            (block) =>
              block.id === targetNodeId ||
              (block.type === "checklist" &&
                block.checks.some((check) => check.id === targetNodeId)),
          ) && (
            <p className="target-unavailable" role="status">
              This target is not available in the selected revision.
            </p>
          )}
        <div className="view-mode" role="group" aria-label="View">
          <button
            aria-pressed={viewMode === "interactive"}
            className="view-mode__option"
            onClick={() => setViewMode("interactive")}
            type="button"
          >
            Interactive
          </button>
          <button
            aria-pressed={viewMode === "print"}
            className="view-mode__option"
            onClick={() => setViewMode("print")}
            type="button"
          >
            Print view (PDF)
          </button>
        </div>
      </TopicHeader>
      {topicData.status === "loading" || topicData.status === "idle" ? (
        <LoadingState label="Loading topic content…" />
      ) : topicData.status === "error" ? (
        <ApiErrorState
          error={topicData.error}
          onRetry={() => setRetryTopic((value) => value + 1)}
        />
      ) : (
        <div className="reader-body">
          <RevisionRail
            changesData={changesData}
            docId={docId}
            approximate={metadata.source === "pdf-only"}
            onToggleChanges={() => setShowChanges((value) => !value)}
            placement="inline"
            previousRevision={changesData.status === "ready" ? changesData.changes.fromRevision : previousRevision}
            revision={pageData.navigation.version.revision}
            showChanges={showChanges}
          />
          {viewMode === "print" ? (
            <Suspense fallback={<LoadingState label="Loading PDF viewer…" />}>
              <PdfPrintView
                changes={changes}
                comparedRevisions={
                  changes
                    ? { from: changes.fromRevision, to: changes.toRevision }
                    : undefined
                }
                docId={docId}
                revision={pageData.navigation.version.revision}
                showChanges={showChanges}
                targetNodeId={targetNodeId}
                topicId={topicData.topic.id}
              />
            </Suspense>
          ) : (
            <ContentBlocks
              changes={showChanges && changes ? changes.blocks : undefined}
              comparedRevisions={
                changes
                  ? { from: changes.fromRevision, to: changes.toRevision }
                  : undefined
              }
              completedChecks={completedChecks}
              dataSource="api"
              docId={docId}
              onResetChecks={resetChecks}
              onToggleCheck={toggleCheck}
              removedTopicsAfter={showChanges && changes ? changes.removedTopicsAfter : []}
              revision={pageData.navigation.version.revision}
              targetNodeId={highlightedTargetId}
              topic={topicData.topic}
            />
          )}
        </div>
      )}
    </ReaderLayout>
  );
}

function RevisionRail({
  approximate,
  changesData,
  docId,
  previousRevision,
  revision,
  showChanges,
  onToggleChanges,
  placement,
}: {
  /** Changes found by comparing PDF text, not by client IDs. */
  approximate: boolean;
  changesData: ChangesData;
  docId: string;
  previousRevision?: number;
  revision: number;
  showChanges: boolean;
  onToggleChanges: () => void;
  /** Shown in the right panel on wide screens, above the content otherwise. */
  placement: "panel" | "inline";
}) {
  let summary: string;
  let count = 0;
  if (previousRevision === undefined) {
    summary = "This is the earliest revision available, so there is nothing to compare with.";
  } else if (changesData.status === "ready") {
    const changes = changesData.changes;
    count =
      changes.blocks.filter((block) => block.status !== "unchanged").length +
      changes.removedTopicsAfter.length +
      (changes.status.includes("moved") ? 1 : 0);
    summary =
      count === 0
        ? `No changes in this topic since Revision ${previousRevision}.`
        : `${count} ${count === 1 ? "change" : "changes"} in this topic since Revision ${previousRevision}. Select a change badge to compare in place.`;
  } else if (changesData.status === "unavailable") {
    summary = changesData.message;
  } else {
    summary = "Checking for changes…";
  }

  return (
    <aside aria-label="Revision" className={`reader-context reader-context--${placement}`}>
      <h2 className="reader-context__heading">
        Revision <span className="reader-context__count">{count || ""}</span>
      </h2>
      {approximate && (
        <p className="reader-context__approximate">
          PDF-only document: changes are found by comparing the text of the two PDFs, so they are
          approximate. A heavily rewritten paragraph shows as removed and added.
        </p>
      )}
      <p>{summary}</p>
      {previousRevision !== undefined && (
        <div className="reader-context__actions">
          <button className="text-button" onClick={onToggleChanges} type="button">
            {showChanges ? "Hide change bars" : "Show change bars"}
          </button>
          <Link
            to={`/compare/${encodeURIComponent(docId)}?from=${previousRevision}&to=${revision}`}
          >
            Compare with previous
          </Link>
        </div>
      )}
    </aside>
  );
}
