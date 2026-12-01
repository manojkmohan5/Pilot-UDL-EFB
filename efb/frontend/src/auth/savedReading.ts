import { LIBRARY_PATH, savedApiResponse } from '../offline/offlineStore';
// Visited reading responses are device copies, not authorization decisions.
const CACHE = 'efb-saved-reading-v1';
export async function savedResponse(url: string): Promise<Response | undefined> {
  try { return await (await caches.open(CACHE)).match(url) ?? undefined; } catch { return undefined; }
}
export async function saveReadingResponse(url: string, response: Response): Promise<void> {
  if (!response.ok || !/\/api\/(documents\/|documents\/?$)/.test(url)) return;
  try { await (await caches.open(CACHE)).put(url, response.clone()); } catch { /* Reading still works when device storage is full. */ }
}
/**
 * Whether this route can be read from the device: a page read earlier, or a
 * revision (or the library) saved for offline reading by this account. Used
 * so an expired session never locks a pilot out of manuals already on the
 * iPad, online or offline. Copies belong to the last signed-in account; a
 * different account signing in removes them (offline/deviceOwner.ts).
 */
export async function hasSavedReading(path: string): Promise<boolean> {
  try {
    if (path === '/') return (await savedApiResponse(LIBRARY_PATH)) !== undefined;
    const match = path.match(/^\/reader\/([^/]+)\/([^/?#]+)/);
    if (!match) return false;
    if ((await savedApiResponse(`/api/documents/${match[1]}/revisions/${match[2]}/navigation/`)) !== undefined) return true;
    const keys = await (await caches.open(CACHE)).keys();
    const prefix = `/api/documents/${match[1]}/revisions/${match[2]}/topics/`;
    return keys.some(key => new URL(key.url).pathname.startsWith(prefix));
  } catch { return false; }
}
