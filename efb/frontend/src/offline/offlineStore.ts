/**
 * Reading the manuals saved on the device (see offlinePackages.ts), for the
 * API client and the PDF view. Kept apart from the download code so the API
 * client can use it without importing the code that calls the API.
 */
import type { DocumentLibraryResponse } from "../types/api";
import {
  OFFLINE_PDF_STORE,
  OFFLINE_RESPONSE_STORE,
  localStorageAvailable,
  openLocalDb,
  requestResult,
  transactionDone,
} from "../utils/localDb";

export const LIBRARY_PATH = "/api/documents/";
const LIBRARY_KEY = "library";

export interface SavedResponse {
  path: string;
  packageKey: string;
  body: unknown;
  savedAt: string;
}

export interface SavedPdf {
  key: string;
  blob: Blob;
}

export const packageKey = (docId: string, revision: number) => `${docId}@${revision}`;

export async function savedApiResponse(path: string): Promise<unknown | undefined> {
  if (!localStorageAvailable()) return undefined;
  try {
    const database = await openLocalDb();
    try {
      const transaction = database.transaction(OFFLINE_RESPONSE_STORE, "readonly");
      const record = await requestResult(
        transaction.objectStore(OFFLINE_RESPONSE_STORE).get(path) as IDBRequest<SavedResponse | undefined>,
      );
      return record?.body;
    } finally {
      database.close();
    }
  } catch {
    return undefined;
  }
}

export async function savedPdf(docId: string, revision: number): Promise<Blob | undefined> {
  if (!localStorageAvailable()) return undefined;
  try {
    const database = await openLocalDb();
    try {
      const transaction = database.transaction(OFFLINE_PDF_STORE, "readonly");
      const record = await requestResult(
        transaction.objectStore(OFFLINE_PDF_STORE).get(packageKey(docId, revision)) as IDBRequest<SavedPdf | undefined>,
      );
      return record?.blob;
    } finally {
      database.close();
    }
  } catch {
    return undefined;
  }
}

/** Keep the library answer, so the library opens offline. */
export async function saveLibrary(library: DocumentLibraryResponse): Promise<void> {
  if (!localStorageAvailable()) return;
  const database = await openLocalDb();
  try {
    const transaction = database.transaction(OFFLINE_RESPONSE_STORE, "readwrite");
    const record: SavedResponse = {
      path: LIBRARY_PATH,
      packageKey: LIBRARY_KEY,
      body: library,
      savedAt: new Date().toISOString(),
    };
    transaction.objectStore(OFFLINE_RESPONSE_STORE).put(record);
    await transactionDone(transaction);
  } finally {
    database.close();
  }
}

