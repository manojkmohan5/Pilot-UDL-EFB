/**
 * Manuals saved on the iPad, so the library, the reader, the PDF and search
 * work with no network.
 *
 * What is kept where:
 * - IndexedDB (utils/localDb.ts) holds the documents themselves: each API
 *   answer the reader asks for (library, navigation, every topic, the PDF
 *   outline) under its own API path, and each PDF as a Blob. The API client
 *   answers from here when the network fails (api/client.ts).
 * - Cache Storage, through the service worker (public/sw.js), holds only the
 *   app itself: HTML, scripts, styles, icons.
 *
 * Rules:
 * - A released revision never changes, so a saved revision is kept until it
 *   leaves the pilot's list: when it is superseded, or when the library stops
 *   listing it (a revision hidden from pilots is removed from the device).
 * - The library and revision status are asked of the network first and fall
 *   back to the saved copy, with statuses recomputed from the saved dates.
 * - A revision is saved in one transaction once everything has downloaded.
 *   An interrupted download leaves nothing half-saved, and the pilot keeps
 *   reading the revision already on the device until the new one is ready.
 * - Removal of old revisions happens only when the server's library has been
 *   read, never from the device's own clock alone: while offline a superseded
 *   revision stays readable and is only labelled superseded.
 */
import { getDocumentLibraryFromApi, getSearchIndexFromApi } from "../api/client";
import { authHeaders } from "../auth/runtime";
import { API_BASE_URL } from "../config/dataSource";
import type {
  PdfOutlineResponse,
  RevisionNavigationResponse,
  TopicContentResponse,
} from "../types/api";
import { recordAudit } from "../utils/auditLog";
import {
  OFFLINE_PACKAGE_STORE,
  OFFLINE_PDF_STORE,
  OFFLINE_RESPONSE_STORE,
  localStorageAvailable,
  openLocalDb,
  requestResult,
  transactionDone,
} from "../utils/localDb";
import { saveIndex } from "../utils/offlineSearchStore";
import { packageKey, type SavedPdf, type SavedResponse } from "./offlineStore";
import { revisionsToKeep } from "./revisionStatus";

const AUTO_SAVE_KEY = "pilot-efb.offline.auto-save";

export interface PackageRecord {
  /** `${docId}@${revision}` */
  key: string;
  docId: string;
  revision: number;
  title: string;
  effectiveDate: string;
  savedAt: string;
  topics: number;
  hasPdf: boolean;
  /** Approximate bytes on the device: JSON text plus the PDF. */
  bytes: number;
}

export interface OfflinePackageResponse {
  documentId: string;
  revision: number;
  revisionDate: string;
  effectiveDate: string;
  navigation: RevisionNavigationResponse;
  topics: TopicContentResponse[];
  pdfOutline: PdfOutlineResponse | null;
}

export type OfflineActivity =
  | { kind: "idle" }
  | { kind: "checking" }
  | { kind: "saving"; docId: string; revision: number; index: number; total: number }
  | { kind: "error"; message: string };

export interface OfflineState {
  packages: PackageRecord[];
  activity: OfflineActivity;
  autoSave: boolean;
  lastCheckedAt?: string;
  /** Revisions the server lists that are not saved yet (an update is waiting). */
  waiting: string[];
  storage?: { usage: number; quota: number; persisted: boolean };
}

export { packageKey };
const base = (docId: string, revision: number) =>
  `/api/documents/${encodeURIComponent(docId)}/revisions/${encodeURIComponent(String(revision))}`;
export const navigationPath = (docId: string, revision: number) => `${base(docId, revision)}/navigation/`;
export const topicPath = (docId: string, revision: number, topicId: string) =>
  `${base(docId, revision)}/topics/${encodeURIComponent(topicId)}/`;
export const pdfOutlinePath = (docId: string, revision: number) => `${base(docId, revision)}/pdf/outline/`;
export const offlinePackagePath = (docId: string, revision: number) => `${base(docId, revision)}/offline-package/`;

// ---------------------------------------------------------------------------
// State shared with the UI

function readAutoSave(): boolean {
  try {
    return localStorage.getItem(AUTO_SAVE_KEY) !== "off";
  } catch {
    return true;
  }
}

let state: OfflineState = { packages: [], activity: { kind: "idle" }, autoSave: readAutoSave(), waiting: [] };
const listeners = new Set<() => void>();

function publish(change: Partial<OfflineState>): void {
  state = { ...state, ...change };
  for (const listener of listeners) listener();
}

export function getOfflineState(): OfflineState {
  return state;
}

export function subscribeToOffline(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function setAutoSave(on: boolean): void {
  try {
    localStorage.setItem(AUTO_SAVE_KEY, on ? "on" : "off");
  } catch {
    // Kept for this session only.
  }
  publish({ autoSave: on });
  if (on) void syncOfflineLibrary();
}

export async function listPackages(): Promise<PackageRecord[]> {
  if (!localStorageAvailable()) return [];
  const database = await openLocalDb();
  try {
    const transaction = database.transaction(OFFLINE_PACKAGE_STORE, "readonly");
    const records = await requestResult(
      transaction.objectStore(OFFLINE_PACKAGE_STORE).getAll() as IDBRequest<PackageRecord[]>,
    );
    return records.sort((a, b) => a.docId.localeCompare(b.docId) || a.revision - b.revision);
  } finally {
    database.close();
  }
}

export async function isSaved(docId: string, revision: number): Promise<boolean> {
  return (await listPackages()).some((record) => record.key === packageKey(docId, revision));
}

// ---------------------------------------------------------------------------
// Saving and removing

function isPackageResponse(value: unknown, docId: string, revision: number): value is OfflinePackageResponse {
  if (!value || typeof value !== "object") return false;
  const body = value as Partial<OfflinePackageResponse>;
  return (
    body.documentId === docId &&
    body.revision === revision &&
    typeof body.effectiveDate === "string" &&
    !!body.navigation &&
    Array.isArray(body.navigation.chapters) &&
    Array.isArray(body.topics) &&
    body.topics.every((topic) => !!topic?.topic && typeof topic.topic.id === "string")
  );
}

async function download(path: string, signal?: AbortSignal): Promise<Response> {
  const response = await fetch(`${API_BASE_URL}${path}`, { headers: { ...authHeaders() }, signal });
  if (!response.ok) throw new Error(`The server answered ${response.status} for ${path}.`);
  return response;
}

/** Download one revision and save it on the device in a single step. */
export async function savePackage(
  docId: string,
  revision: number,
  title: string,
  signal?: AbortSignal,
): Promise<PackageRecord> {
  const packageResponse = await download(offlinePackagePath(docId, revision), signal);
  const text = await packageResponse.text();
  const body: unknown = JSON.parse(text);
  if (!isPackageResponse(body, docId, revision)) {
    throw new Error(`The saved copy of ${docId} Revision ${revision} did not match the expected shape.`);
  }
  let pdf: Blob | undefined;
  if (body.pdfOutline) {
    const pdfResponse = await download(`${base(docId, revision)}/pdf/`, signal);
    pdf = await pdfResponse.blob();
  }

  const key = packageKey(docId, revision);
  const savedAt = new Date().toISOString();
  const record: PackageRecord = {
    key,
    docId,
    revision,
    title,
    effectiveDate: body.effectiveDate,
    savedAt,
    topics: body.topics.length,
    hasPdf: !!pdf,
    bytes: text.length + (pdf?.size ?? 0),
  };

  const database = await openLocalDb();
  try {
    // Replace any earlier copy of this revision, all in one transaction.
    const transaction = database.transaction(
      [OFFLINE_RESPONSE_STORE, OFFLINE_PDF_STORE, OFFLINE_PACKAGE_STORE],
      "readwrite",
    );
    const responses = transaction.objectStore(OFFLINE_RESPONSE_STORE);
    const oldKeys = await requestResult(responses.index("package").getAllKeys(key));
    for (const oldKey of oldKeys) responses.delete(oldKey);
    const put = (path: string, value: unknown) =>
      responses.put({ path, packageKey: key, body: value, savedAt } satisfies SavedResponse);
    put(navigationPath(docId, revision), body.navigation);
    for (const topic of body.topics) put(topicPath(docId, revision, topic.topic.id), topic);
    if (body.pdfOutline) put(pdfOutlinePath(docId, revision), body.pdfOutline);
    if (pdf) transaction.objectStore(OFFLINE_PDF_STORE).put({ key, blob: pdf } satisfies SavedPdf);
    else transaction.objectStore(OFFLINE_PDF_STORE).delete(key);
    transaction.objectStore(OFFLINE_PACKAGE_STORE).put(record);
    await transactionDone(transaction);
  } finally {
    database.close();
  }
  return record;
}

export async function removePackage(key: string): Promise<void> {
  if (!localStorageAvailable()) return;
  const database = await openLocalDb();
  try {
    const transaction = database.transaction(
      [OFFLINE_RESPONSE_STORE, OFFLINE_PDF_STORE, OFFLINE_PACKAGE_STORE],
      "readwrite",
    );
    const responses = transaction.objectStore(OFFLINE_RESPONSE_STORE);
    const keys = await requestResult(responses.index("package").getAllKeys(key));
    for (const responseKey of keys) responses.delete(responseKey);
    transaction.objectStore(OFFLINE_PDF_STORE).delete(key);
    transaction.objectStore(OFFLINE_PACKAGE_STORE).delete(key);
    await transactionDone(transaction);
  } finally {
    database.close();
  }
}

// ---------------------------------------------------------------------------
// Keeping the device in step with the server

async function refreshStorage(): Promise<void> {
  try {
    if (!navigator.storage?.estimate) return;
    const [estimate, persisted] = await Promise.all([
      navigator.storage.estimate(),
      navigator.storage.persisted?.() ?? Promise.resolve(false),
    ]);
    publish({ storage: { usage: estimate.usage ?? 0, quota: estimate.quota ?? 0, persisted } });
  } catch {
    // Informational only.
  }
}

export async function refreshPackages(): Promise<void> {
  try {
    publish({ packages: await listPackages() });
  } catch {
    // Storage unreadable: show nothing saved rather than fail.
  }
  await refreshStorage();
}

/** Ask the browser not to clear saved manuals under storage pressure. */
async function askToKeepStorage(): Promise<void> {
  try {
    if (navigator.storage?.persist && !(await navigator.storage.persisted?.())) {
      await navigator.storage.persist();
    }
  } catch {
    // Not supported: Safari keeps the data only if the app is on the Home Screen.
  }
}

let syncing: Promise<void> | undefined;

/**
 * Compare the server's library with what is saved, download what is missing,
 * remove what the pilot may no longer see, and refresh the search index.
 * Concurrent calls share one run.
 */
export function syncOfflineLibrary(options: { force?: boolean } = {}): Promise<void> {
  syncing ??= runSync(options).finally(() => {
    syncing = undefined;
  });
  return syncing;
}

async function runSync({ force = false }: { force?: boolean }): Promise<void> {
  if (!localStorageAvailable()) return;
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    await refreshPackages();
    return;
  }
  publish({ activity: { kind: "checking" } });
  const library = await getDocumentLibraryFromApi();
  if (!library.ok || library.data === undefined) {
    publish({ activity: { kind: "idle" } });
    await refreshPackages();
    return;
  }
  // The client keeps the library itself; this only works out the differences.
  const wanted = revisionsToKeep(library.data);
  const wantedKeys = new Set(wanted.map(({ docId, revision }) => packageKey(docId, revision.revision)));
  const saved = await listPackages();
  const savedKeys = new Set(saved.map((record) => record.key));
  const missing = wanted.filter(({ docId, revision }) => !savedKeys.has(packageKey(docId, revision.revision)));
  publish({ waiting: missing.map(({ docId, revision }) => `${docId} Revision ${revision.revision}`) });

  if (state.autoSave || force) {
    if (missing.length) await askToKeepStorage();
    for (const [index, { docId, revision }] of missing.entries()) {
      publish({ activity: { kind: "saving", docId, revision: revision.revision, index, total: missing.length } });
      try {
        const record = await savePackage(docId, revision.revision, revision.metadata.title);
        void recordAudit("offline.revision_saved", {
          documentId: docId,
          revision: revision.revision,
          details: { topics: record.topics, bytes: record.bytes },
        });
        publish({ waiting: state.waiting.filter((entry) => entry !== `${docId} Revision ${revision.revision}`) });
      } catch (error) {
        // Keep what is on the device; the next check tries again.
        publish({
          activity: {
            kind: "error",
            message: `${docId} Revision ${revision.revision} could not be saved: ${
              error instanceof Error ? error.message : "unknown error"
            }`,
          },
        });
        await refreshPackages();
        return;
      }
      await refreshPackages();
    }
    // Only once the new revisions are in: remove the ones pilots no longer see.
    for (const record of saved) {
      if (!wantedKeys.has(record.key)) {
        await removePackage(record.key);
        void recordAudit("offline.revision_removed", { documentId: record.docId, revision: record.revision });
      }
    }
    const index = await getSearchIndexFromApi();
    if (index.ok) {
      try {
        await saveIndex(index.data.documents);
      } catch {
        // Search still works online; the next check tries again.
      }
    }
  }
  publish({ activity: { kind: "idle" }, lastCheckedAt: new Date().toISOString() });
  await refreshPackages();
}

let started = false;

/** Check for new revisions at start-up, on sign-in, on reconnect, on return to the app and every 15 minutes. */
export function startOfflineSync(): () => void {
  if (started || typeof window === "undefined") return () => undefined;
  started = true;
  const sync = () => void syncOfflineLibrary();
  const onVisible = () => document.visibilityState === "visible" && sync();
  window.addEventListener("online", sync);
  // Sign-in (auth/session.ts) has already cleared another account's copies; save this account's now.
  window.addEventListener("efb-signed-in", sync);
  document.addEventListener("visibilitychange", onVisible);
  const timer = window.setInterval(sync, 15 * 60_000);
  void refreshPackages().then(sync);
  return () => {
    started = false;
    window.removeEventListener("online", sync);
    window.removeEventListener("efb-signed-in", sync);
    document.removeEventListener("visibilitychange", onVisible);
    window.clearInterval(timer);
  };
}
