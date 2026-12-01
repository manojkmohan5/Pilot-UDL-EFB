import { formatDay } from "../../app/format";
import type { Document, Revision } from "../../app/types";

const IN_PROGRESS_WORDS: Record<string, string> = { draft: "a draft", review: "in review", approved: "approved" };

function arrival(revision: Revision): string {
  const verb = revision.source === "oxygen" ? "received from Oxygen XML Editor" : "uploaded";
  const by = revision.author && revision.source !== "oxygen" ? ` by ${revision.author.name}` : "";
  return `${verb}${by} on ${formatDay(revision.created_at)}`;
}

/** One or two plain sentences that say which revision applies today and what is coming. */
export function bannerSentences(doc: Document): string[] {
  const live = doc.in_force;
  const next = doc.upcoming[0];
  const inProgress = doc.revisions
    .filter((r) => r.state in IN_PROGRESS_WORDS)
    .sort((a, b) => b.number - a.number)[0];
  if (inProgress) {
    // A scheduled revision is still named: it, not the one in progress, is what takes effect next.
    // A revision is named by its effective date, so "takes effect" needs no second date.
    const until = next ? ` until the ${next.label} revision takes effect` : "";
    return [
      `The revision proposed for ${inProgress.label} is ${IN_PROGRESS_WORDS[inProgress.state]}, ${arrival(inProgress)}.`,
      live ? `The ${live.label} revision stays in force${until}.` : next ? `No revision is in force${until}.` : "No revision is in force yet.",
    ];
  }
  return [
    live ? `The ${live.label} revision is in force.` : "No revision is in force yet.",
    ...(next ? [`The ${next.label} revision is scheduled and takes effect that day.`] : []),
  ];
}
