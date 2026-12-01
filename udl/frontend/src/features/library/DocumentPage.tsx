import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { api } from "../../app/api";
import { useMe } from "../../app/auth";
import { useDocuments } from "../../app/Dashboard";
import { usePageTitle } from "../../app/pageTitle";
import { formatDay, formatNumber } from "../../app/format";
import { Icon } from "../../app/Icon";
import { DOC_TYPE_LABEL, PILOT_DOWNLOAD_LABEL, PILOT_DOWNLOAD_MEANING, SOURCE_LABEL, type Document, type Revision } from "../../app/types";
import { ManualForms } from "../forms/ManualForms";
import { bannerSentences } from "./banner";
import { BlockView, ComplianceTags } from "./Blocks";
import { SsiChip } from "./LibraryPage";
import { pdfUrl, xmlUrl, type TopicResponse, type TreeChapter, type TreeResponse, type TreeSection, type TreeTopic } from "./types";

const NEW_TAB = <span className="muted">(opens in a new tab)</span>;

function PdfLink({ revisionId, page, className, ssi }: { revisionId: number; page?: number | null; className?: string; ssi?: boolean }) {
  return (
    <a href={pdfUrl(revisionId, page)} target="_blank" rel="noreferrer" className={className}>
      {page ? `Open PDF page ${page}` : "Open PDF"} {ssi && <span className="muted">(watermarked)</span>} {NEW_TAB}
    </a>
  );
}

/** The faint name, user ID and time over an SSI manual's text, as on its PDF: a picture of it can be traced. */
function Watermark({ text }: { text: string }) {
  return (
    <div className="ssi-watermark" aria-hidden="true">
      {Array.from({ length: 120 }, (_, i) => (
        <span key={i}>{text}</span>
      ))}
    </div>
  );
}

function watermarkText(name: string, username: string): string {
  const now = new Date();
  const months = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${name} · ${username} · ${pad(now.getDate())} ${months[now.getMonth()]} ${now.getFullYear()} ${pad(now.getHours())}:${pad(now.getMinutes())} · SSI`;
}

/** The chapters and sections that hold a topic a compliance tag applies to, with only those topics. */
export function filteredChapters(chapters: TreeChapter[], tag: string): TreeChapter[] {
  return chapters
    .map((c) => ({
      ...c,
      sections: c.sections
        .map((s) => ({ ...s, topics: s.topics.filter((topic) => topic.compliance_in.includes(tag)) }))
        .filter((s) => s.topics.length > 0),
    }))
    .filter((c) => c.sections.length > 0);
}

/** The contents. With a compliance `filter`, only the topics it applies to, under their chapters and
 * sections, all shown; every link keeps the filter. */
function Tree({
  chapters,
  current,
  open,
  toggle,
  filter,
  linkTo,
}: {
  chapters: TreeChapter[];
  current: string | null;
  open: Set<string>;
  toggle: (id: string) => void;
  filter: string | null;
  linkTo: (nodeId: string) => string;
}) {
  const shown = filter ? filteredChapters(chapters, filter) : chapters;
  const isOpen = (id: string) => Boolean(filter) || open.has(id);
  const label = (node: TreeChapter | TreeSection) =>
    filter ? (
      <span className="tree-heading">
        {node.number} {node.title}
      </span>
    ) : (
      <button type="button" aria-expanded={open.has(node.node_id)} onClick={() => toggle(node.node_id)}>
        {node.number} {node.title}
      </button>
    );
  return (
    <nav className="panel tree" aria-label="Contents">
      <ul>
        {shown.map((chapter) => (
          <li key={chapter.node_id}>
            {label(chapter)}
            {isOpen(chapter.node_id) && (
              <ul>
                {chapter.sections.map((section) => (
                  <li key={section.node_id}>
                    {label(section)}
                    {isOpen(section.node_id) && (
                      <ul>
                        {section.topics.map((topic) => (
                          <li key={topic.node_id}>
                            <Link to={linkTo(topic.node_id)} aria-current={topic.node_id === current ? "true" : undefined}>
                              {topic.number} {topic.title} {topic.ssi && <SsiChip />}
                            </Link>
                          </li>
                        ))}
                      </ul>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </nav>
  );
}

function Reader({
  revision,
  data,
  watermark,
  filter,
  matches,
  linkTo,
}: {
  revision: Revision;
  data: TopicResponse;
  watermark?: string;
  filter: string | null;
  /** With a filter: the topics it applies to, in order; Previous and Next walk these. */
  matches: TreeTopic[];
  linkTo: (nodeId: string) => string;
}) {
  const [showIds, setShowIds] = useState(false);
  // `n` makes a repeated message a new node, so pressing Copy ID twice is announced twice.
  const [copied, setCopied] = useState({ text: "", ok: true, n: 0 });
  const { topic, focus } = data;
  const whole = Boolean(filter && topic.compliance.includes(filter));
  const blocks = filter && !whole ? data.blocks.filter((b) => b.compliance.includes(filter)) : data.blocks;
  const at = filter ? matches.findIndex((t) => t.node_id === topic.node_id) : -1;
  const prev = filter ? (at > 0 ? matches[at - 1] : null) : data.prev;
  const next = filter ? (at >= 0 ? (matches[at + 1] ?? null) : (matches[0] ?? null)) : data.next;
  const among = filter ? ` tagged ${filter}` : "";
  const heading = useRef<HTMLHeadingElement>(null);
  const shown = useRef<string | null>(null);

  useEffect(() => {
    const key = `${topic.node_id}:${focus ?? ""}`;
    if (shown.current === key) return; // StrictMode runs effects twice in development
    const first = shown.current === null;
    shown.current = key;
    setCopied((c) => ({ text: "", ok: true, n: c.n }));
    const target = focus ? document.getElementById(`block-${focus}`) : null;
    if (target) {
      // A deep link or a search result names a block: show it and put keyboard focus on it.
      target.scrollIntoView?.({ block: "center" });
      target.focus({ preventScroll: true });
    } else if (!first && document.activeElement === document.body) {
      // The control that was used is gone (Next at the last topic becomes a disabled button):
      // continue from the new topic's heading instead of the top of the page.
      heading.current?.focus();
    }
  }, [topic.node_id, focus]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(topic.node_id);
      setCopied((c) => ({ text: `Copied ${topic.node_id}.`, ok: true, n: c.n + 1 }));
    } catch {
      setCopied((c) => ({ text: `Could not copy. Select the ID ${topic.node_id} and copy it yourself.`, ok: false, n: c.n + 1 }));
    }
  };

  return (
    <article className={watermark ? "panel reader reader-ssi" : "panel reader"} aria-labelledby="topic-heading">
      {watermark && <Watermark text={watermark} />}
      <header className="reader-head">
        <p className="muted">
          {data.chapter.number} {data.chapter.title} › {data.section.number} {data.section.title}
        </p>
        <h2 id="topic-heading" tabIndex={-1} ref={heading}>
          {topic.number} {topic.title} {topic.ssi && <SsiChip />}
        </h2>
        {topic.compliance.length > 0 && <ComplianceTags tags={topic.compliance} label="Compliance, whole topic" />}
        <div className="actions">
          <span className="mono">{topic.node_id}</span>
          <button type="button" className="btn btn-sm" onClick={copy}>
            Copy ID
          </button>
          {topic.pdf_page && revision.has_pdf && <PdfLink revisionId={revision.id} page={topic.pdf_page} ssi={Boolean(watermark)} />}
          <label className="check">
            <input type="checkbox" checked={showIds} onChange={(e) => setShowIds(e.target.checked)} /> Show node IDs
          </label>
        </div>
        <p role="status" className={copied.ok ? "ok" : "form-error"}>
          {copied.text && <span key={copied.n}>{copied.text}</span>}
        </p>
      </header>
      {filter && (
        <p className="banner compliance-note">
          {whole
            ? `The ${filter} tag applies to this whole topic.`
            : blocks.length
              ? `Showing ${blocks.length} of ${data.blocks.length} blocks: the ones tagged ${filter}.`
              : `No content of this topic is tagged ${filter}.`}
        </p>
      )}
      {blocks.map((block) => (
        <BlockView key={block.block_id} block={block} showIds={showIds} focus={focus} />
      ))}
      <nav className="pager" aria-label="Topics">
        {prev ? (
          <Link className="btn" to={linkTo(prev.node_id)}>
            Previous: {prev.number} {prev.title}
          </Link>
        ) : (
          <button type="button" className="btn" disabled>
            Previous: none, this is the first topic{among}
          </button>
        )}
        {next ? (
          <Link className="btn" to={linkTo(next.node_id)}>
            Next: {next.number} {next.title}
          </Link>
        ) : (
          <button type="button" className="btn" disabled>
            Next: none, this is the last topic{among}
          </button>
        )}
      </nav>
    </article>
  );
}

function Details({ doc, revision }: { doc: Document; revision: Revision }) {
  const counts = revision.counts;
  return (
    <section className="panel" aria-labelledby="details-heading">
      <div className="panel-head">
        <h2 id="details-heading" className="panel-title">
          Details of the {revision.label} revision
        </h2>
        <div className="actions">
          {revision.has_xml &&
            (doc.downloads_allowed ? (
              <a className="btn btn-sm" href={xmlUrl(revision.id)} download>
                Download XML
              </a>
            ) : (
              <span className="muted">Downloads are off for SSI manuals.</span>
            ))}
          {revision.has_pdf && <PdfLink revisionId={revision.id} className="btn btn-sm" ssi={doc.ssi} />}
        </div>
      </div>
      <dl className="details panel-body">
        <div><dt><Icon name="layers" />Type</dt><dd>{DOC_TYPE_LABEL[doc.doc_type]}</dd></div>
        <div><dt><Icon name="plane" />Applicability</dt><dd>{doc.applicability || "Not set"}</dd></div>
        <div><dt><Icon name="building" />Owner department</dt><dd>{doc.owner_department || "Not set"}</dd></div>
        <div><dt><Icon name="user" />Owner contact</dt><dd>{doc.owner_contact?.name ?? "Not set"}</dd></div>
        <div><dt><Icon name="shield" />State</dt><dd>{revision.state_label}</dd></div>
        <div><dt><Icon name="inbox" />Source</dt><dd>{SOURCE_LABEL[revision.source]}</dd></div>
        <div><dt><Icon name="calendar" />Effective date</dt><dd>{revision.label} <span className="muted">· names this revision</span></dd></div>
        {revision.revision_date_differs && (
          <div><dt><Icon name="clock" />Revision date</dt><dd>{formatDay(revision.revision_date)}</dd></div>
        )}
        {revision.issue && <div><dt><Icon name="tag" />Issue</dt><dd>{revision.issue}</dd></div>}
        <div><dt><Icon name="note" />Change summary</dt><dd>{revision.change_summary || "None given"}</dd></div>
        <div><dt><Icon name="info" />Classification</dt><dd>{revision.classification || "None given"}</dd></div>
        <div><dt><Icon name="tag" />Tags</dt><dd>{doc.tags.length ? doc.tags.join(", ") : "No tags"}</dd></div>
        <div><dt><Icon name="repeat" />Review cycle</dt><dd>{doc.review_cycle || "Not set"}</dd></div>
        <div><dt><Icon name="calendar" />Next review</dt><dd>{doc.next_review ? formatDay(doc.next_review) : "Not set"}</dd></div>
        <div><dt><Icon name="lock" />SSI marking</dt><dd>{doc.ssi ? "Marked as sensitive security information (SSI)" : "Not marked as SSI"}</dd></div>
        <div>
          <dt><Icon name="check" />Compliance tags</dt>
          <dd>{revision.compliance.length ? revision.compliance.join(", ") : "None in this revision"}</dd>
        </div>
        <div>
          <dt><Icon name="plane" />Pilot app download</dt>
          <dd>
            {PILOT_DOWNLOAD_LABEL[doc.pilot_download]} <span className="muted">· {PILOT_DOWNLOAD_MEANING[doc.pilot_download]}</span>
          </dd>
        </div>
        <div>
          <dt>
            <Icon name="doc" />
            Contents
          </dt>
          <dd>
            {counts.topics !== undefined
              ? `${formatNumber(counts.chapters)} chapters, ${formatNumber(counts.sections)} sections, ${formatNumber(counts.topics)} topics, ${formatNumber(counts.blocks)} blocks`
              : "PDF only"}
            {revision.pdf_pages ? `, ${formatNumber(revision.pdf_pages)} PDF ${revision.pdf_pages === 1 ? "page" : "pages"}` : ""}
          </dd>
        </div>
        <div><dt><Icon name="audit" />Sequence number</dt><dd>{revision.number} <span className="muted">· the order revisions were issued in</span></dd></div>
      </dl>
    </section>
  );
}

export function DocumentPage() {
  const { docId, revId } = useParams();
  const [params, setParams] = useSearchParams();
  const documents = useDocuments();
  const me = useMe();
  const doc = documents.data?.find((d) => d.doc_id === docId);
  const revision = doc && (revId ? doc.revisions.find((r) => String(r.id) === revId) : (doc.in_force ?? doc.revisions[0]));
  usePageTitle(doc && revision ? `${doc.doc_id} ${revision.label}` : "Library");

  // A released revision never changes: its contents are fetched once, not every 30 seconds.
  const fixed = revision?.status === "released" ? { staleTime: Infinity, refetchInterval: false as const } : {};
  const tree = useQuery({
    queryKey: ["library", "tree", revision?.id],
    queryFn: ({ signal }) => api<TreeResponse>(`/api/library/revisions/${revision!.id}/tree/`, { signal }),
    enabled: Boolean(revision),
    ...fixed,
  });
  // A compliance filter in the address (?compliance=IOSA), used only when this revision has that tag.
  const tagParam = params.get("compliance") ?? "";
  const filter = revision?.compliance.includes(tagParam) ? tagParam : null;
  const matches = useMemo(
    () => (tree.data && filter ? filteredChapters(tree.data.chapters, filter).flatMap((c) => c.sections.flatMap((s) => s.topics)) : []),
    [tree.data, filter],
  );
  const linkTo = (nodeId: string) => `?${new URLSearchParams({ node: nodeId, ...(filter ? { compliance: filter } : {}) })}`;
  const firstTopic = (filter && matches[0]?.node_id) || tree.data?.chapters[0]?.sections[0]?.topics[0]?.node_id;
  const node = params.get("node") || firstTopic || null; // an empty ?node= opens the first topic
  const topic = useQuery({
    queryKey: ["library", "topic", revision?.id, node],
    queryFn: ({ signal }) => api<TopicResponse>(`/api/library/revisions/${revision!.id}/topics/${encodeURIComponent(node!)}/`, { signal }),
    enabled: Boolean(revision && node && tree.data && tree.data.chapters.length > 0),
    // Keep the topic on screen while the next one of the same revision loads, so the link that was
    // used keeps keyboard focus; never across revisions, where it would show the wrong revision.
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[2] === revision?.id ? previous : undefined),
    ...fixed,
  });

  const [open, setOpen] = useState<Set<string>>(new Set());
  const chapterId = topic.data?.chapter.node_id;
  const sectionId = topic.data?.section.node_id;
  useEffect(() => {
    if (chapterId && sectionId) setOpen((was) => new Set([...was, chapterId, sectionId]));
  }, [chapterId, sectionId]);
  // Choosing a tag keeps the topic open when the tag applies to it, else opens the first one it applies to.
  const chooseFilter = (tag: string) => {
    const next = new URLSearchParams(params);
    if (tag) next.set("compliance", tag);
    else next.delete("compliance");
    const here = tree.data?.chapters.flatMap((c) => c.sections.flatMap((s) => s.topics)).find((t) => t.node_id === topic.data?.topic.node_id);
    if (tag && !here?.compliance_in.includes(tag)) next.delete("node");
    setParams(next);
  };
  const toggle = (id: string) =>
    setOpen((was) => {
      const now = new Set(was);
      if (!now.delete(id)) now.add(id);
      return now;
    });

  if (documents.isPending) {
    return (
      <p className="page-status" role="status">
        Loading the document…
      </p>
    );
  }
  // A failed refresh keeps the page; only a first load that failed replaces it.
  if (!documents.data) {
    return (
      <p className="page-status" role="alert">
        Could not load the document: {documents.error?.message}
      </p>
    );
  }
  // Cached from before a new revision was stored (an upload, say): wait for the refresh that
  // opening the page starts before saying it is not there.
  if ((!doc || !revision) && documents.isFetching && !documents.isFetchedAfterMount) {
    return (
      <p className="page-status" role="status">
        Loading the document…
      </p>
    );
  }
  if (!doc || !revision) {
    return (
      <div className="page">
        <h1>{doc ? "Revision not found" : "Document not found"}</h1>
        <p role="alert">
          {doc ? `${doc.doc_id} has no revision at this address.` : `There is no document with the ID ${docId}.`} Go back to the{" "}
          <Link to={doc ? `/library/${doc.doc_id}` : "/library"}>{doc ? "document" : "library"}</Link> and choose again.
        </p>
      </div>
    );
  }

  return (
    <div className="page stack">
      <header className="page-head">
        <p className="eyebrow">
          <Link to="/library">Library</Link> › <span className="mono">{doc.doc_id}</span>
        </p>
        <h1>
          {doc.title} {doc.ssi && <SsiChip />}
        </h1>
      </header>

      {documents.isError && (
        <p className="banner" role="alert">
          Could not refresh the documents: {documents.error.message} The page shows what was loaded before.
        </p>
      )}

      {doc.ssi && (
        <p className="banner banner-warn">
          <strong>SSI.</strong> This manual contains sensitive security information. Only people cleared for SSI can open it, and each
          opening and download is recorded.
        </p>
      )}
      <p className="banner">{bannerSentences(doc).join(" ")}</p>

      <nav aria-label="Revisions">
        <ul className="revisions">
          {doc.revisions.map((r) => (
            <li key={r.id}>
              <Link to={`/library/${encodeURIComponent(doc.doc_id)}/rev/${r.id}`} aria-current={r.id === revision.id ? "true" : undefined}>
                {r.id === revision.id && <motion.span layoutId="revision-tab" className="tab-rule" transition={{ type: "spring", stiffness: 420, damping: 36 }} />}
                <span>
                  {r.label} <span className="state" data-state={r.state}>{r.state_label}</span>
                  <span className="sr-only">,</span>{" "}
                </span>
                <span className="muted">
                  {r.revision_date_differs ? `Revision date ${formatDay(r.revision_date)}` : r.issue || SOURCE_LABEL[r.source]}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </nav>

      <Details doc={doc} revision={revision} />
      <ManualForms docId={doc.doc_id} />

      {tree.isPending && <p role="status">Loading the contents of {revision.label}…</p>}
      {tree.isError && (
        <p role="alert">
          {tree.data
            ? `Could not refresh the contents of ${revision.label}: ${tree.error.message} The page shows what was loaded before.`
            : `Could not load the contents of ${revision.label}: ${tree.error.message}`}
        </p>
      )}
      {tree.data && tree.data.chapters.length === 0 && (
        <section className="panel" aria-labelledby="outline-heading">
          <div className="panel-head">
            <h2 id="outline-heading" className="panel-title">
              Outline
            </h2>
            {revision.has_pdf && <PdfLink revisionId={revision.id} className="btn btn-sm" />}
          </div>
          <p className="panel-body muted">This document exists as a PDF only, so it is read in the PDF. The outline lists its sections.</p>
          {tree.data.outline?.length ? (
            <ul className="outline">
              {tree.data.outline.map((entry, i) => (
                <li key={i}>
                  <span>{entry.title}</span>
                  <PdfLink revisionId={revision.id} page={entry.page} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="empty">This PDF has no outline. Use Open PDF to read it.</p>
          )}
        </section>
      )}
      {tree.data && tree.data.chapters.length > 0 && (
        <>
          {revision.compliance.length > 0 && (
            <div className="panel panel-body compliance-filter">
              <div className="field">
                <label htmlFor="compliance-filter">Compliance filter</label>
                <select
                  id="compliance-filter"
                  value={filter ?? ""}
                  onChange={(e) => chooseFilter(e.target.value)}
                  aria-describedby="compliance-filter-status"
                >
                  <option value="">All content</option>
                  {revision.compliance.map((tag) => (
                    <option key={tag} value={tag}>
                      {tag}
                    </option>
                  ))}
                </select>
              </div>
              <p id="compliance-filter-status" role="status" className="muted">
                {filter
                  ? `${matches.length} ${matches.length === 1 ? "topic has" : "topics have"} content tagged ${filter}. The contents, Previous and Next show only those.`
                  : "This revision has compliance tags. Choose one to see only the content it applies to."}
              </p>
            </div>
          )}
          <div className="reader-layout">
            <Tree
                chapters={tree.data.chapters}
                current={topic.data?.topic.node_id ?? null}
                open={open}
                toggle={toggle}
                filter={filter}
                linkTo={linkTo}
              />
            <div aria-busy={topic.isPending || topic.isPlaceholderData}>
              <p role="status" className="sr-only">
                {topic.isPending || topic.isPlaceholderData ? "Loading the topic…" : topic.data ? `Showing ${topic.data.topic.number} ${topic.data.topic.title}.` : ""}
              </p>
              {(topic.isPending || topic.isPlaceholderData) && <p className="muted">Loading the topic…</p>}
              {topic.isError && (
                <p role="alert" className="banner">
                  {topic.data && !topic.isPlaceholderData
                    ? `Could not refresh this topic: ${topic.error.message} It shows what was loaded before.`
                    : `${topic.error.message} Choose a topic from the contents.`}
                </p>
              )}
              {topic.data && (
                <Reader
                  revision={revision}
                  data={topic.data}
                  filter={filter}
                  matches={matches}
                  linkTo={linkTo}
                  watermark={doc.ssi && me.data?.user ? watermarkText(me.data.user.name, me.data.user.username) : undefined}
                />
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
