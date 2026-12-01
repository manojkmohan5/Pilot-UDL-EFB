/**
 * Keeps one account's saved manuals away from the next account on a shared iPad.
 *
 * The server decides who may read what (backend/documents/access.py), but
 * copies already on the device would otherwise stay readable offline after a
 * pilot of another fleet signs in. So, when a DIFFERENT account signs in, the
 * previous account's device copies are removed before the new session starts:
 * saved revisions and PDFs, the saved library, the offline search index and
 * the cache of pages read earlier. The same account signing in again keeps
 * them, so emergency reading after a session expires still works.
 *
 * Notes, highlights and bookmarks are not removed: they are already kept per
 * owner (utils/annotationStore.ts), and unsynced ones must not be lost.
 */
import {
  OFFLINE_PACKAGE_STORE,
  OFFLINE_PDF_STORE,
  OFFLINE_RESPONSE_STORE,
  SEARCH_INDEX_STORE,
  localStorageAvailable,
  openLocalDb,
  transactionDone,
} from "../utils/localDb";

export const DEVICE_OWNER_KEY = "efb.offline.owner.v1";
export const SAVED_READING_CACHE = "efb-saved-reading-v1";
const STORES = [OFFLINE_RESPONSE_STORE, OFFLINE_PDF_STORE, OFFLINE_PACKAGE_STORE, SEARCH_INDEX_STORE];

export interface DeviceCopyStorage {
  readOwner(): string | null;
  writeOwner(owner: string): void;
  clearCopies(): Promise<void>;
}

async function clearDatabaseCopies(): Promise<void> {
  if (!localStorageAvailable()) return;
  const database = await openLocalDb();
  try {
    const transaction = database.transaction(STORES, "readwrite");
    for (const name of STORES) transaction.objectStore(name).clear();
    await transactionDone(transaction);
  } finally {
    database.close();
  }
}

export const browserStorage: DeviceCopyStorage = {
  readOwner: () => {
    try { return localStorage.getItem(DEVICE_OWNER_KEY); } catch { return null; }
  },
  writeOwner: (owner) => {
    try { localStorage.setItem(DEVICE_OWNER_KEY, owner); } catch { /* storage full or blocked */ }
  },
  clearCopies: async () => {
    await clearDatabaseCopies();
    if (typeof caches !== "undefined") await caches.delete(SAVED_READING_CACHE);
  },
};

/**
 * Make ``employeeId`` the owner of this device's saved manuals.
 * Returns true when another account's copies were removed.
 * Throws if they could not be removed: the caller must not start the session.
 */
export async function claimDeviceCopies(
  employeeId: string,
  storage: DeviceCopyStorage = browserStorage,
): Promise<boolean> {
  const owner = employeeId.trim().toLowerCase();
  // Copies saved before this rule existed have no recorded owner: treat them as another account's.
  if (storage.readOwner() === owner) return false;
  await storage.clearCopies();
  storage.writeOwner(owner);
  return true;
}
