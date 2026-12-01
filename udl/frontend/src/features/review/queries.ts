/** Data for the Compare and Review pages. Query keys start with "review". */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../app/api";
import type { CompareResult, Comment, Decision, KeyCheck, Queue, QueueItem, RowFilter, TopicDetail } from "./types";

export const reviewKeys = {
  all: ["review"] as const,
  compare: (from: number, to: number, kind: RowFilter, q: string) => ["review", "compare", from, to, kind, q] as const,
  topic: (from: number, to: number, nodeId: string) => ["review", "topic", from, to, nodeId] as const,
  keyCheck: (from: number, to: number) => ["review", "key-check", from, to] as const,
  marks: (from: number, to: number) => ["review", "marks", from, to] as const,
  queue: ["review", "queue"] as const,
  revision: (id: number) => ["review", "revision", id] as const,
  comments: (id: number) => ["review", "comments", id] as const,
  decisions: (id: number) => ["review", "decisions", id] as const,
};

export function useCompare(from: number | null, to: number | null, kind: RowFilter = "all", q = "") {
  return useQuery({
    queryKey: reviewKeys.compare(from ?? 0, to ?? 0, kind, q),
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ from: String(from), to: String(to), kind });
      if (q) params.set("q", q);
      return api<CompareResult>(`/api/review/compare/?${params}`, { signal });
    },
    enabled: from !== null && to !== null && from !== to,
    // Keep the rows on screen while a filter changes, never while the pair of revisions changes:
    // rows of another pair would open a topic that is not in this one.
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === (from ?? 0) && previousQuery?.queryKey[3] === (to ?? 0) ? previous : undefined,
  });
}

export function useTopicDetail(from: number, to: number, nodeId: string | null) {
  return useQuery({
    queryKey: reviewKeys.topic(from, to, nodeId ?? ""),
    queryFn: ({ signal }) => api<TopicDetail>(`/api/review/compare/${from}/${to}/topics/${encodeURIComponent(nodeId ?? "")}/`, { signal }),
    enabled: nodeId !== null,
  });
}

export function useKeyCheck(from: number | null, to: number | null) {
  return useQuery({
    queryKey: reviewKeys.keyCheck(from ?? 0, to ?? 0),
    queryFn: ({ signal }) => api<KeyCheck>(`/api/review/compare/${from}/${to}/key-check/`, { signal }),
    enabled: from !== null && to !== null && from !== to,
  });
}

/** The changed topics this person ticked as reviewed in the comparison from -> to. */
export function useReviewMarks(from: number | null, to: number | null) {
  return useQuery({
    queryKey: reviewKeys.marks(from ?? 0, to ?? 0),
    queryFn: ({ signal }) => api<{ node_ids: string[] }>(`/api/review/compare/${from}/${to}/reviewed/`, { signal }),
    enabled: from !== null && to !== null && from !== to,
  });
}

/** Tick or clear one topic. The tick shows at once and is undone if the server refuses it. */
export function useToggleMark(from: number, to: number) {
  const client = useQueryClient();
  const key = reviewKeys.marks(from, to);
  const mutationKey = ["review", "mark", from, to];
  const flip = (nodeId: string, reviewed: boolean) =>
    client.setQueryData<{ node_ids: string[] }>(key, (old) => {
      const ids = new Set(old?.node_ids ?? []);
      if (reviewed) ids.add(nodeId);
      else ids.delete(nodeId);
      return { node_ids: [...ids] };
    });
  return useMutation({
    mutationKey,
    mutationFn: ({ nodeId, reviewed }: { nodeId: string; reviewed: boolean }) =>
      api(`/api/review/compare/${from}/${to}/reviewed/${encodeURIComponent(nodeId)}/`, { method: reviewed ? "PUT" : "DELETE" }),
    onMutate: async ({ nodeId, reviewed }) => {
      await client.cancelQueries({ queryKey: key });
      flip(nodeId, reviewed);
    },
    // Undo only the tick that failed: other ticks sent meanwhile stay.
    onError: (_error, { nodeId, reviewed }) => flip(nodeId, !reviewed),
    // Refetch once the last tick in flight has settled, so an early answer cannot undo a later tick.
    onSettled: () => {
      if (client.isMutating({ mutationKey }) === 1) void client.invalidateQueries({ queryKey: key });
    },
  });
}

export function useQueue() {
  return useQuery({ queryKey: reviewKeys.queue, queryFn: ({ signal }) => api<Queue>("/api/review/queue/", { signal }) });
}

export function useReviewRevision(id: number) {
  return useQuery({
    queryKey: reviewKeys.revision(id),
    queryFn: ({ signal }) => api<QueueItem>(`/api/review/revisions/${id}/`, { signal }),
  });
}

export function useComments(id: number) {
  return useQuery({
    queryKey: reviewKeys.comments(id),
    queryFn: ({ signal }) => api<Comment[]>(`/api/review/revisions/${id}/comments/`, { signal }),
  });
}

export function useDecisions(id: number) {
  return useQuery({
    queryKey: reviewKeys.decisions(id),
    queryFn: ({ signal }) => api<Decision[]>(`/api/review/revisions/${id}/decisions/`, { signal }),
  });
}
