/**
 * The reader's on-device database (IndexedDB), shared by the offline search
 * index, the audit outbox, pilots' annotations and saved manuals. Version 2
 * added the outbox, version 3 the annotations and version 4 the saved
 * manuals (see offline/offlinePackages.ts). An upgrade only creates the
 * stores that are missing, so notes and queued events already on the device
 * survive it.
 */
const DATABASE = "pilot-efb";
const VERSION = 4;
export const SEARCH_INDEX_STORE = "search-index";
export const AUDIT_OUTBOX_STORE = "audit-outbox";
export const ANNOTATION_STORE = "annotations";
/** Saved API answers (library, navigation, topics, PDF outline), keyed by API path. */
export const OFFLINE_RESPONSE_STORE = "offline-responses";
/** Saved PDF renditions, one Blob per document revision. */
export const OFFLINE_PDF_STORE = "offline-pdfs";
/** One record per saved document revision: what was saved and when. */
export const OFFLINE_PACKAGE_STORE = "offline-packages";

export function localStorageAvailable(): boolean {
  try {
    return typeof indexedDB !== "undefined" && indexedDB !== null;
  } catch {
    return false;
  }
}

export function openLocalDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE, VERSION);
    request.onupgradeneeded = () => {
      const database = request.result;
      if (!database.objectStoreNames.contains(SEARCH_INDEX_STORE)) {
        database.createObjectStore(SEARCH_INDEX_STORE, { keyPath: "docId" });
      }
      if (!database.objectStoreNames.contains(AUDIT_OUTBOX_STORE)) {
        database.createObjectStore(AUDIT_OUTBOX_STORE, { keyPath: "id" });
      }
      if (!database.objectStoreNames.contains(ANNOTATION_STORE)) {
        database.createObjectStore(ANNOTATION_STORE, { keyPath: "id" });
      }
      if (!database.objectStoreNames.contains(OFFLINE_RESPONSE_STORE)) {
        const responses = database.createObjectStore(OFFLINE_RESPONSE_STORE, { keyPath: "path" });
        responses.createIndex("package", "packageKey", { unique: false });
      }
      if (!database.objectStoreNames.contains(OFFLINE_PDF_STORE)) {
        database.createObjectStore(OFFLINE_PDF_STORE, { keyPath: "key" });
      }
      if (!database.objectStoreNames.contains(OFFLINE_PACKAGE_STORE)) {
        database.createObjectStore(OFFLINE_PACKAGE_STORE, { keyPath: "key" });
      }
    };
    request.onsuccess = () => {
      const database = request.result;
      // Another tab upgrading the database: step aside instead of blocking it.
      database.onversionchange = () => database.close();
      resolve(database);
    };
    request.onerror = () => reject(request.error);
  });
}

export function transactionDone(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error);
    transaction.onabort = () => reject(transaction.error);
  });
}

export function requestResult<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}
