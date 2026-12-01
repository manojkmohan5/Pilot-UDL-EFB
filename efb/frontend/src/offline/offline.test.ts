import { afterEach, describe, expect, it, vi } from "vitest";
import type { DocumentLibraryResponse, DocumentRevision } from "../types/api";
import { deriveStatuses, revisionsToKeep, revisionToday, withStatusesFor } from "./revisionStatus";

const saved = new Map<string, unknown>();
vi.mock("./offlineStore", () => ({
  LIBRARY_PATH: "/api/documents/",
  saveLibrary: vi.fn(async (library: unknown) => void saved.set("/api/documents/", library)),
  savedApiResponse: vi.fn(async (path: string) => saved.get(path)),
  savedPdf: vi.fn(async () => undefined),
  packageKey: (docId: string, revision: number) => `${docId}@${revision}`,
}));

const { getDocumentLibraryFromApi, getRevisionNavigationFromApi, searchFromApi } = await import("../api/client");

function revision(number: number, effectiveDate: string, status: DocumentRevision["status"] = "current"): DocumentRevision {
  return {
    revision: number,
    revisionDate: "2026-01-01",
    effectiveDate,
    status,
    metadata: {
      docId: "FM-S100",
      title: "Sample Flight Manual",
      docType: "FM",
      applicability: "SAMPLE-100",
      revision: number,
      revisionDate: "2026-01-01",
      effectiveDate,
      owner: "Sample",
      changeSummary: "",
      classification: "SYNTHETIC",
    },
  };
}

const library: DocumentLibraryResponse = {
  documents: [
    {
      id: "FM-S100",
      namespace: "urn:sample",
      docType: "FM",
      availableRevisions: [
        revision(1, "2026-07-01", "superseded"),
        revision(2, "2026-10-01", "current"),
        revision(3, "2026-12-01", "upcoming"),
      ],
    },
  ],
};

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

afterEach(() => {
  vi.unstubAllGlobals();
  saved.clear();
});

describe("revision status on the device", () => {
  it("uses the server's rule: latest effective date is current, future ones upcoming", () => {
    const statuses = deriveStatuses(library.documents[0].availableRevisions, "2026-11-20");
    expect([...statuses.entries()]).toEqual([
      [1, "superseded"],
      [2, "current"],
      [3, "upcoming"],
    ]);
  });

  it("marks the saved revision superseded once the upcoming one takes effect offline", () => {
    const later = withStatusesFor(library, "2026-12-01");
    expect(later.documents[0].availableRevisions.map((entry) => entry.status)).toEqual([
      "superseded",
      "superseded",
      "current",
    ]);
  });

  it("breaks a tie on the effective date by the higher revision", () => {
    const statuses = deriveStatuses([{ revision: 4, effectiveDate: "2026-01-01" }, { revision: 5, effectiveDate: "2026-01-01" }], "2026-02-01");
    expect(statuses.get(5)).toBe("current");
    expect(statuses.get(4)).toBe("superseded");
  });

  it("keeps the current and upcoming revisions only", () => {
    expect(revisionsToKeep(library).map(({ revision }) => revision.revision)).toEqual([2, 3]);
  });

  it("works out today in America/Chicago, where effective dates change", () => {
    // 23:30 in Chicago is already the next day in UTC: the date stays Chicago's.
    expect(revisionToday(new Date("2026-11-20T23:30:00-06:00"))).toBe("2026-11-20");
    expect(revisionToday(new Date("2026-12-01T06:00:00Z"))).toBe("2026-12-01");
    expect(revisionToday(new Date("2026-12-01T05:59:00Z"))).toBe("2026-11-30");
  });
});

describe("API client with saved manuals", () => {
  it("keeps the library when online and serves it with fresh statuses when offline", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(library)));
    expect((await getDocumentLibraryFromApi()).ok).toBe(true);
    expect(saved.has("/api/documents/")).toBe(true);

    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-02T12:00:00Z"));
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const offline = await getDocumentLibraryFromApi();
    vi.useRealTimers();
    expect(offline.ok).toBe(true);
    if (offline.ok) {
      expect(offline.data.documents[0].availableRevisions.map((entry) => entry.status)).toEqual([
        "superseded",
        "superseded",
        "current",
      ]);
    }
  });

  it("opens a saved revision's navigation with no network", async () => {
    const navigation = {
      document: { id: "FM-S100", namespace: "urn:sample", docType: "FM" },
      version: { revision: 2, metadata: revision(2, "2026-10-01").metadata },
      chapters: [],
    };
    saved.set("/api/documents/FM-S100/revisions/2/navigation/", navigation);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const result = await getRevisionNavigationFromApi("FM-S100", 2);
    expect(result).toEqual({ ok: true, data: navigation });
  });

  it("reads the saved copy when the server is down", async () => {
    const navigation = {
      document: { id: "FM-S100", namespace: "urn:sample", docType: "FM" },
      version: { revision: 2, metadata: revision(2, "2026-10-01").metadata },
      chapters: [],
    };
    saved.set("/api/documents/FM-S100/revisions/2/navigation/", navigation);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("Bad gateway", { status: 502 })));
    expect((await getRevisionNavigationFromApi("FM-S100", 2)).ok).toBe(true);
  });

  it("still reports a network error for something not saved, so search falls back to the offline index", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const result = await searchFromApi("engine fire", {});
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error.kind).toBe("network");
  });
});
