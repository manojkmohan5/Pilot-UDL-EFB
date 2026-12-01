/** Words shown for states and authors on the review screens. */
import { SOURCE_LABEL } from "../../app/types";
import type { QueueItem } from "./types";

/** Lower-case state words for running text: "Compared with Rev 12, in force". */
export const STATE_WORDS: Record<string, string> = {
  draft: "draft",
  review: "in review",
  approved: "approved",
  scheduled: "scheduled",
  in_force: "in force",
  superseded: "superseded",
};

/** The author's name; a revision received through the Oxygen API has no author. */
export function authorName(item: Pick<QueueItem, "author" | "source">): string {
  if (item.author) return item.author.name;
  if (item.source === "oxygen") return SOURCE_LABEL.oxygen;
  return "—";
}
