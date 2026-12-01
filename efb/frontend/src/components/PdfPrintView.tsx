import { authHeaders } from "../auth/runtime";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import * as pdfjs from "pdfjs-dist/legacy/build/pdf.mjs";
import type { PDFDocumentProxy, PDFPageProxy, RenderTask } from "pdfjs-dist/legacy/build/pdf.mjs";
import type { TextItem } from "pdfjs-dist/types/src/display/api";
import workerUrl from "pdfjs-dist/legacy/build/pdf.worker.min.mjs?url";
import {
  getPdfOutlineFromApi,
  pdfFileUrl,
  type ApiClientError,
} from "../api/client";
import type { BlockChange, NodeChangesResponse, PdfOutlineResponse } from "../types/api";
import { savedPdf } from "../offline/offlineStore";
import { locateText, type PlacedBox, type TextRun } from "../utils/pdfLocate";
import { findInPdf, nextZoom, type PdfFindHit, ZOOM_MAX, ZOOM_MIN } from "./pdfControls";
import {
  BlockChangePanel,
  RemovedChangePanel,
  blockText,
  excerpt,
  removedBlockText,
  removedTopicText,
  type ComparedRevisions,
} from "./ChangeMarkers";
import { ApiErrorState, LoadingState } from "./RequestStates";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

/** Topics rarely span more than a few pages; this bounds the work per view. */
const MAX_PAGES = 8;
/**
 * Share of the page height, at top and bottom, that holds running headers and
 * footers. In the sample renditions those baselines sit at 3.6% and 95.5% and
 * body text runs from 9.2% to 91%.
 */
const PAGE_MARGIN = 0.06;
/** Pages shown after a page jump. */
const JUMP_PAGES = 3;
const documents = new Map<string, Promise<PDFDocumentProxy>>();

/** The copy saved on the iPad when there is one, else the server's. */
async function openDocument(docId: string, revision: number): Promise<PDFDocumentProxy> {
  const saved = await savedPdf(docId, revision);
  if (saved) {
    return pdfjs.getDocument({ data: new Uint8Array(await saved.arrayBuffer()) }).promise;
  }
  return pdfjs.getDocument({ url: pdfFileUrl(docId, revision), httpHeaders: authHeaders() }).promise;
}

function loadDocument(docId: string, revision: number): Promise<PDFDocumentProxy> {
  const key = `${docId}@${revision}`;
  let pending = documents.get(key);
  if (!pending) {
    pending = openDocument(docId, revision);
    pending.catch(() => documents.delete(key));
    documents.set(key, pending);
  }
  return pending;
}

interface Marker {
  key: string;
  tone: "changed" | "removed" | "target";
  label: string;
  /** One box per page; the badge sits on the first. */
  boxes: PlacedBox[];
  panel?: ReactNode;
}

interface PageMark {
  marker: Marker;
  box: PlacedBox;
  first: boolean;
}

interface Unplaced {
  key: string;
  label: string;
  excerpt: string;
  reason: string;
  panel: ReactNode;
}

const REASONS = {
  "not-found": "its text was not found on the topic's pages",
  ambiguous: "the same text appears more than once on these pages",
  "too-short": "it is too short to locate reliably",
  "no-anchor": "the text around it could not be located",
} as const;

function PdfPage({
  pdf,
  pageNumber,
  width,
  markers,
  openKey,
  onToggle,
  onRuns,
  highlight,
}: {
  pdf: PDFDocumentProxy;
  pageNumber: number;
  width: number;
  markers: PageMark[];
  openKey?: string;
  onToggle: (key: string) => void;
  onRuns: (page: number, runs: TextRun[]) => void;
  /** Words found by "Find in PDF", marked on the page. */
  highlight?: string;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState<{ width: number; height: number }>();
  const [allRuns, setAllRuns] = useState<TextRun[]>([]);

  useEffect(() => {
    let cancelled = false;
    let task: RenderTask | undefined;
    void pdf.getPage(pageNumber).then(async (page: PDFPageProxy) => {
      if (cancelled || !canvasRef.current) return;
      const scale = width / page.getViewport({ scale: 1 }).width;
      const viewport = page.getViewport({ scale });
      const ratio = window.devicePixelRatio || 1;
      const canvas = canvasRef.current;
      canvas.width = Math.floor(viewport.width * ratio);
      canvas.height = Math.floor(viewport.height * ratio);
      setSize({ width: viewport.width, height: viewport.height });
      const context = canvas.getContext("2d");
      if (!context) return;
      // One render per canvas at a time: a second render on the same canvas
      // while the first is running fails, so the previous task is cancelled.
      task = page.render({
        canvasContext: context,
        viewport,
        transform: ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0],
      });
      try {
        await task.promise;
      } catch {
        return;
      }
      const content = await page.getTextContent();
      if (cancelled) return;
      // Running headers and footers sit in the top and bottom margins. They are
      // left out so a paragraph that crosses a page break reads as one text.
      const margin = viewport.height * PAGE_MARGIN;
      const placed: TextRun[] = content.items
        .filter((item): item is TextItem => "str" in item && item.str.trim() !== "")
        .map((item) => {
          const transformed = pdfjs.Util.transform(viewport.transform, item.transform);
          const height = Math.hypot(transformed[2], transformed[3]);
          return {
            page: pageNumber,
            text: item.str,
            left: transformed[4],
            top: transformed[5] - height,
            width: item.width * scale,
            height,
          };
        });
      setAllRuns(placed);
      const runs = placed.filter((run) => {
        const baseline = run.top + run.height;
        return baseline > margin && baseline < viewport.height - margin;
      });
      onRuns(pageNumber, runs);
    });
    return () => {
      cancelled = true;
      task?.cancel();
    };
  }, [pdf, pageNumber, width, onRuns]);

  const open = markers.find(({ marker, first }) => first && marker.key === openKey && marker.panel)?.marker;
  const needle = highlight?.trim().toLowerCase();
  const found = needle ? allRuns.filter((run) => run.text.toLowerCase().includes(needle)) : [];
  return (
    <div className="pdf-page">
      <div className="pdf-page__sheet" style={size}>
        <canvas aria-label={`PDF page ${pageNumber}`} ref={canvasRef} style={size} />
        {found.map((run, index) => (
          <div
            aria-hidden="true"
            className="pdf-find-hit"
            key={`find-${index}`}
            style={{ left: run.left - 2, top: run.top - 2, width: run.width + 4, height: run.height + 4 }}
          />
        ))}
        {markers.map(({ marker, box, first }) => (
          <div
            className={`pdf-mark pdf-mark--${marker.tone}`}
            key={marker.key}
            style={{ top: box.top - 3, height: Math.max(box.bottom - box.top + 6, 4) }}
          >
            {first && marker.panel ? (
              <button
                aria-expanded={openKey === marker.key}
                className={`change-badge pdf-mark__badge change-badge--${marker.tone === "removed" ? "removed" : "modified"}`}
                onClick={() => onToggle(marker.key)}
                type="button"
              >
                {marker.label}
              </button>
            ) : null}
          </div>
        ))}
      </div>
      <p className="pdf-page__number">Page {pageNumber}</p>
      {open && <div className="pdf-page__panel">{open.panel}</div>}
    </div>
  );
}

function boxBelow(boxes: PlacedBox[]): PlacedBox[] {
  const box = boxes[boxes.length - 1];
  return [{ page: box.page, top: box.bottom + 2, bottom: box.bottom + 6 }];
}

function boxAbove(boxes: PlacedBox[]): PlacedBox[] {
  const box = boxes[0];
  return [{ page: box.page, top: box.top - 8, bottom: box.top - 4 }];
}

export default function PdfPrintView({
  docId,
  revision,
  topicId,
  targetNodeId,
  changes,
  comparedRevisions,
  showChanges,
}: {
  docId: string;
  revision: number;
  topicId: string;
  targetNodeId?: string;
  changes?: NodeChangesResponse;
  comparedRevisions?: ComparedRevisions;
  showChanges: boolean;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [outline, setOutline] = useState<
    { status: "loading" } | { status: "error"; error: ApiClientError } | { status: "ready"; data: PdfOutlineResponse }
  >({ status: "loading" });
  const [pdf, setPdf] = useState<PDFDocumentProxy>();
  const [pdfError, setPdfError] = useState<string>();
  const [runsByPage, setRunsByPage] = useState<Record<number, TextRun[]>>({});
  const [openKey, setOpenKey] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  /** 1 = fit to width. */
  const [zoom, setZoom] = useState(1);
  /** A page the pilot jumped to; undefined shows the topic's own pages. */
  const [jumpPage, setJumpPage] = useState<number>();
  const [pageDraft, setPageDraft] = useState("");
  const [findDraft, setFindDraft] = useState("");
  const [findOpen, setFindOpen] = useState(false);
  const [find, setFind] = useState<
    { status: "idle" } | { status: "searching"; term: string; done: number } | { status: "done"; term: string; hits: PdfFindHit[] }
  >({ status: "idle" });
  const pinch = useRef<{ distance: number; zoom: number } | undefined>(undefined);
  const [pinchScale, setPinchScale] = useState(1);

  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    const measure = (value: number) => setWidth(Math.min(Math.floor(value), 900));
    // Measure now as well: a resize observer only reports once the page paints.
    measure(element.getBoundingClientRect().width);
    const observer = new ResizeObserver(([entry]) => measure(entry.contentRect.width));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setOutline({ status: "loading" });
    void getPdfOutlineFromApi(docId, revision, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      setOutline(result.ok ? { status: "ready", data: result.data } : { status: "error", error: result.error });
    });
    return () => controller.abort();
  }, [docId, revision, attempt]);

  useEffect(() => {
    let cancelled = false;
    setPdfError(undefined);
    loadDocument(docId, revision).then(
      (loaded) => !cancelled && setPdf(loaded),
      () => !cancelled && setPdfError("The PDF rendition could not be opened."),
    );
    return () => {
      cancelled = true;
    };
  }, [docId, revision]);

  const location = outline.status === "ready" ? outline.data.nodes[topicId] : undefined;
  const pageCount = pdf?.numPages ?? (outline.status === "ready" ? outline.data.pageCount : 0);
  const topicPages = useMemo(() => {
    if (!location) return [];
    const last = Math.min(location.endPage, location.page + MAX_PAGES - 1);
    return Array.from({ length: last - location.page + 1 }, (_, index) => location.page + index);
  }, [location]);
  const pages = useMemo(() => {
    if (jumpPage === undefined) return topicPages;
    const last = Math.min(pageCount || jumpPage, jumpPage + JUMP_PAGES - 1);
    return Array.from({ length: last - jumpPage + 1 }, (_, index) => jumpPage + index);
  }, [jumpPage, topicPages, pageCount]);
  const renderWidth = Math.round(width * zoom);

  useEffect(() => {
    setJumpPage(undefined);
  }, [topicId, revision]);

  useEffect(() => {
    setRunsByPage({});
    setOpenKey(undefined);
  }, [topicId, revision, renderWidth, jumpPage]);

  // Pinch to zoom on the iPad (two fingers), and on a trackpad (ctrl + wheel).
  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    const distance = (touches: TouchList) =>
      Math.hypot(touches[0].clientX - touches[1].clientX, touches[0].clientY - touches[1].clientY);
    const onStart = (event: TouchEvent) => {
      if (event.touches.length === 2) pinch.current = { distance: distance(event.touches), zoom };
    };
    const onMove = (event: TouchEvent) => {
      if (!pinch.current || event.touches.length !== 2) return;
      event.preventDefault();
      setPinchScale(distance(event.touches) / pinch.current.distance);
    };
    const onEnd = () => {
      if (!pinch.current) return;
      const start = pinch.current;
      pinch.current = undefined;
      setPinchScale((scale) => {
        setZoom(Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round(start.zoom * scale * 20) / 20)));
        return 1;
      });
    };
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey) return;
      event.preventDefault();
      setZoom((value) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round(value * (1 - event.deltaY / 200) * 20) / 20)));
    };
    element.addEventListener("touchstart", onStart, { passive: true });
    element.addEventListener("touchmove", onMove, { passive: false });
    element.addEventListener("touchend", onEnd);
    element.addEventListener("touchcancel", onEnd);
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      element.removeEventListener("touchstart", onStart);
      element.removeEventListener("touchmove", onMove);
      element.removeEventListener("touchend", onEnd);
      element.removeEventListener("touchcancel", onEnd);
      element.removeEventListener("wheel", onWheel);
    };
  }, [zoom]);

  const goToPage = (page: number) => {
    if (!pageCount) return;
    const clamped = Math.min(pageCount, Math.max(1, Math.round(page)));
    setJumpPage(topicPages.includes(clamped) && clamped === topicPages[0] ? undefined : clamped);
    containerRef.current?.scrollIntoView?.({ block: "start" });
  };
  const firstShown = pages[0];
  const lastShown = pages[pages.length - 1];

  const runFind = async (term: string) => {
    if (!pdf || !term.trim()) {
      setFind({ status: "idle" });
      return;
    }
    setFind({ status: "searching", term, done: 0 });
    const hits = await findInPdf(pdf, term, (done) =>
      setFind((current) => (current.status === "searching" && current.term === term ? { ...current, done } : current)),
    );
    setFind((current) => (current.status === "searching" && current.term === term ? { status: "done", term, hits } : current));
  };

  const onRuns = useMemo(
    () => (page: number, runs: TextRun[]) =>
      setRunsByPage((previous) => ({ ...previous, [page]: runs })),
    [],
  );

  const allRuns = useMemo(() => {
    // Change bars belong to the topic's own pages, not a page jumped to.
    if (jumpPage !== undefined) return undefined;
    if (!pages.length || pages.some((page) => !runsByPage[page])) return undefined;
    return pages.flatMap((page) => runsByPage[page]);
  }, [pages, runsByPage, jumpPage]);

  const { markers, unplaced } = useMemo(() => {
    const placedMarkers: Marker[] = [];
    const notPlaced: Unplaced[] = [];
    if (!allRuns) return { markers: placedMarkers, unplaced: notPlaced };

    if (targetNodeId && targetNodeId !== topicId && changes) {
      const target = changes.blocks.find((entry) => entry.id === targetNodeId && entry.current);
      if (target?.current) {
        const placement = locateText(allRuns, blockText(target.current));
        if (placement.placed) {
          placedMarkers.push({ key: `target-${target.id}`, tone: "target", label: "Linked", boxes: placement.boxes });
        }
      }
    }

    if (!showChanges || !changes || !comparedRevisions) {
      return { markers: placedMarkers, unplaced: notPlaced };
    }

    const close = () => setOpenKey(undefined);
    const blocks = changes.blocks;
    // First pass: locate every current block, changed or not, so removed
    // content can be anchored to its neighbours.
    const placements = blocks.map((entry) =>
      entry.current ? locateText(allRuns, blockText(entry.current)) : undefined,
    );
    const placedAt = (index: number) => {
      const placement = placements[index];
      return placement?.placed ? placement.boxes : undefined;
    };
    // The heading of whatever follows this topic in the outline marks where
    // the topic ends. Headings carry unique numbers, so they locate reliably.
    const outlineIds = outline.status === "ready" ? Object.keys(outline.data.nodes) : [];
    const nextId = outlineIds[outlineIds.indexOf(topicId) + 1];
    const nextHeading =
      nextId && outline.status === "ready"
        ? // Headings can be two words ("Section 4"); still accepted only if unique.
          locateText(allRuns, outline.data.nodes[nextId].heading, 2)
        : undefined;
    let topicEnd = nextHeading?.placed ? boxAbove(nextHeading.boxes) : undefined;
    if (!topicEnd && !nextId) {
      // The last topic of the document has no next heading: its end is just
      // below its last paragraph that was located.
      for (let index = blocks.length - 1; index >= 0; index -= 1) {
        const boxes = blocks[index].status === "removed" ? undefined : placedAt(index);
        if (boxes) {
          topicEnd = boxBelow(boxes);
          break;
        }
      }
    }

    /** Below the nearest located block before ``index``, else above the next one. */
    const anchorFor = (index: number): PlacedBox[] | undefined => {
      for (let i = index - 1; i >= 0; i -= 1) {
        if (blocks[i].status === "removed") continue;
        const before = placedAt(i);
        if (before) return boxBelow(before);
        break;
      }
      for (let i = index + 1; i < blocks.length; i += 1) {
        if (blocks[i].status === "removed") continue;
        const after = placedAt(i);
        if (after) return boxAbove(after);
        break;
      }
      return index === blocks.length - 1 && topicEnd ? topicEnd : undefined;
    };

    blocks.forEach((entry: BlockChange, index) => {
      if (entry.status === "removed") {
        const panel = (
          <RemovedChangePanel onClose={close} previous={removedBlockText(entry)} revisions={comparedRevisions} />
        );
        const boxes = anchorFor(index);
        if (boxes) {
          placedMarkers.push({ key: entry.id, tone: "removed", label: "Removed", boxes, panel });
        } else {
          notPlaced.push({
            key: entry.id,
            label: "Removed",
            excerpt: excerpt(entry.previous ? blockText(entry.previous) : ""),
            reason: REASONS["no-anchor"],
            panel,
          });
        }
        return;
      }
      if (!entry.current || (entry.status !== "modified" && entry.status !== "added")) return;

      const placement = placements[index];
      const label = entry.status === "added" ? "Added" : "Modified";
      const panel = <BlockChangePanel change={entry} onClose={close} revisions={comparedRevisions} />;
      if (placement?.placed) {
        placedMarkers.push({ key: entry.id, tone: "changed", label, boxes: placement.boxes, panel });
      } else if (placement) {
        notPlaced.push({
          key: entry.id,
          label,
          excerpt: excerpt(blockText(entry.current)),
          reason: REASONS[placement.reason],
          panel,
        });
      }
    });

    changes.removedTopicsAfter.forEach((topic) => {
      const panel = (
        <RemovedChangePanel onClose={close} previous={removedTopicText(topic)} revisions={comparedRevisions} />
      );
      if (topicEnd) {
        placedMarkers.push({
          key: `topic-${topic.id}`,
          tone: "removed",
          label: "Removed",
          boxes: topicEnd,
          panel,
        });
      } else {
        notPlaced.push({
          key: `topic-${topic.id}`,
          label: "Removed",
          excerpt: topic.title.split(/\s+/).includes(topic.number)
            ? topic.title
            : `${topic.number} ${topic.title}`,
          reason: REASONS["no-anchor"],
          panel,
        });
      }
    });
    return { markers: placedMarkers, unplaced: notPlaced };
  }, [allRuns, changes, comparedRevisions, outline, showChanges, targetNodeId, topicId]);

  useEffect(() => {
    const target = markers.find((marker) => marker.tone === "target");
    if (!target || !containerRef.current) return;
    const element = containerRef.current.querySelector(".pdf-mark--target");
    element?.scrollIntoView?.({ block: "center" });
  }, [markers]);

  const toggle = (key: string) => setOpenKey((current) => (current === key ? undefined : key));
  const openUnplaced = unplaced.find((item) => item.key === openKey);

  return (
    <div className="pdf-view" ref={containerRef}>
      <p className="visually-hidden">
        Print view of the PDF rendition, Revision {revision}. Change bars are placed by matching
        text on the page; changes that cannot be placed with certainty are listed below the page.
      </p>
      {outline.status === "loading" && <LoadingState label="Loading PDF outline…" />}
      {outline.status === "error" && (
        <ApiErrorState error={outline.error} onRetry={() => setAttempt((value) => value + 1)} />
      )}
      {outline.status === "ready" && !location && (
        <p className="target-unavailable">This topic has no entry in the PDF outline.</p>
      )}
      {pdfError && <p className="target-unavailable" role="alert">{pdfError}</p>}
      <div
        className="pdf-view__pages"
        style={pinchScale !== 1 ? { transform: `scale(${pinchScale})`, transformOrigin: "top left" } : undefined}
      >
      {pdf && width > 0 &&
        pages.map((page) => (
          <PdfPage
            highlight={find.status === "done" && find.hits.some((hit) => hit.page === page) ? find.term : undefined}
            key={`${revision}-${page}-${renderWidth}`}
            markers={markers.flatMap((marker) =>
              marker.boxes
                .map((box, index) => ({ marker, box, first: index === 0 }))
                .filter(({ box }) => box.page === page),
            )}
            onRuns={onRuns}
            onToggle={toggle}
            openKey={openKey}
            pageNumber={page}
            pdf={pdf}
            width={renderWidth}
          />
        ))}
      </div>
      {pdf && (
        // Floats over the bottom of the page while it scrolls, like the
        // iPad's own PDF viewer, so the page starts right under the tabs.
        <div className="pdf-dock">
          {findOpen && (
            <section aria-label="Find in PDF" className="pdf-dock__panel">
              <form
                className="pdf-dock__find"
                onSubmit={(event) => {
                  event.preventDefault();
                  void runFind(findDraft);
                }}
                role="search"
              >
                <label>
                  <span className="visually-hidden">Find in PDF</span>
                  <input
                    autoFocus
                    enterKeyHint="search"
                    onChange={(event) => setFindDraft(event.target.value)}
                    placeholder="Find in PDF"
                    type="search"
                    value={findDraft}
                  />
                </label>
                <button type="submit">Find</button>
              </form>
              {find.status === "searching" && (
                <p className="pdf-find__status" role="status">
                  Searching… {find.done} of {pageCount} pages
                </p>
              )}
              {find.status === "done" && (
                <div aria-label="Find in PDF results" className="pdf-find" role="region">
                  <p role="status">
                    {find.hits.length
                      ? `Found on ${find.hits.length} page${find.hits.length === 1 ? "" : "s"}.`
                      : `“${find.term}” was not found in this PDF.`}{" "}
                    <button onClick={() => setFind({ status: "idle" })} type="button">
                      Clear
                    </button>
                  </p>
                  {find.hits.length > 0 && (
                    <ol>
                      {find.hits.slice(0, 50).map((hit) => (
                        <li key={hit.page}>
                          <button onClick={() => goToPage(hit.page)} type="button">
                            Page {hit.page}
                          </button>{" "}
                          <span>{hit.snippet}</span>
                        </li>
                      ))}
                    </ol>
                  )}
                </div>
              )}
            </section>
          )}
          <div aria-label="PDF controls" className="pdf-controls" role="toolbar">
            <button
              aria-label="Previous page"
              disabled={!firstShown || firstShown <= 1}
              onClick={() => goToPage((firstShown ?? 1) - 1)}
              type="button"
            >
              ‹
            </button>
            <form
              className="pdf-controls__page"
              onSubmit={(event) => {
                event.preventDefault();
                const page = Number(pageDraft);
                if (Number.isFinite(page) && page >= 1) goToPage(page);
                setPageDraft("");
                (document.activeElement as HTMLElement | null)?.blur();
              }}
            >
              <label>
                <span className="visually-hidden">Go to page</span>
                <input
                  enterKeyHint="go"
                  inputMode="numeric"
                  max={pageCount || undefined}
                  min={1}
                  onChange={(event) => setPageDraft(event.target.value)}
                  placeholder={firstShown ? String(firstShown) : "Page"}
                  type="number"
                  value={pageDraft}
                />
              </label>
              <span className="pdf-controls__of">/ {pageCount}</span>
              <button className="visually-hidden" tabIndex={-1} type="submit">
                Go
              </button>
            </form>
            <button
              aria-label="Next page"
              disabled={!lastShown || lastShown >= pageCount}
              onClick={() => goToPage((jumpPage ?? lastShown ?? 0) + 1)}
              type="button"
            >
              ›
            </button>
            {jumpPage !== undefined && location && (
              <button className="pdf-controls__text" onClick={() => setJumpPage(undefined)} type="button">
                Back to topic
              </button>
            )}
            <span aria-hidden="true" className="pdf-controls__divider" />
            <button aria-label="Zoom out" disabled={zoom <= ZOOM_MIN} onClick={() => setZoom((z) => nextZoom(z, -1))} type="button">
              −
            </button>
            <button
              aria-label={`Fit width (now ${Math.round(zoom * pinchScale * 100)}%)`}
              className="pdf-controls__zoom"
              onClick={() => setZoom(1)}
              title="Fit width"
              type="button"
            >
              {Math.round(zoom * pinchScale * 100)}%
            </button>
            <button aria-label="Zoom in" disabled={zoom >= ZOOM_MAX} onClick={() => setZoom((z) => nextZoom(z, 1))} type="button">
              +
            </button>
            <span aria-hidden="true" className="pdf-controls__divider" />
            <button
              aria-expanded={findOpen}
              aria-label="Find in PDF"
              className={findOpen ? "is-on" : undefined}
              onClick={() => setFindOpen((open) => !open)}
              type="button"
            >
              <svg aria-hidden="true" fill="none" height="18" stroke="currentColor" strokeLinecap="round" strokeWidth="2" viewBox="0 0 24 24" width="18">
                <circle cx="11" cy="11" r="7" />
                <path d="M20 20l-3.5-3.5" />
              </svg>
            </button>
          </div>
        </div>
      )}
      {unplaced.length > 0 && (
        <section aria-label="Changes not shown on the page" className="pdf-unplaced">
          <h3>Not shown on the page ({unplaced.length})</h3>
          <ul>
            {unplaced.map((item) => (
              <li key={item.key}>
                <button
                  aria-expanded={openKey === item.key}
                  className={`change-badge change-badge--${item.label.startsWith("Removed") ? "removed" : "modified"}`}
                  onClick={() => toggle(item.key)}
                  type="button"
                >
                  {item.label}
                </button>{" "}
                <span>{item.excerpt}</span>
                <span className="pdf-unplaced__reason"> Not placed: {item.reason}.</span>
              </li>
            ))}
          </ul>
          {openUnplaced && <div className="pdf-page__panel">{openUnplaced.panel}</div>}
        </section>
      )}
    </div>
  );
}
