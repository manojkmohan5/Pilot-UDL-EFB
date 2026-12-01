import { useSyncExternalStore } from "react";
import {
  getOfflineState,
  packageKey,
  setAutoSave,
  subscribeToOffline,
  syncOfflineLibrary,
  type OfflineState,
} from "./offlinePackages";

export function useOfflineState(): OfflineState {
  return useSyncExternalStore(subscribeToOffline, getOfflineState, getOfflineState);
}

function useOnline(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      window.addEventListener("online", onChange);
      window.addEventListener("offline", onChange);
      return () => {
        window.removeEventListener("online", onChange);
        window.removeEventListener("offline", onChange);
      };
    },
    () => navigator.onLine,
    () => true,
  );
}

export function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

/** True when running from the Home Screen (installed), where Safari keeps saved data. */
function installed(): boolean {
  try {
    return (
      window.matchMedia?.("(display-mode: standalone)").matches === true ||
      (navigator as Navigator & { standalone?: boolean }).standalone === true
    );
  } catch {
    return false;
  }
}

function isAppleTouchDevice(): boolean {
  return /iPad|iPhone/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
}

/** "On this iPad" chip for one revision in the library. */
export function SavedChip({ docId, revision }: { docId: string; revision: number }) {
  const { packages } = useOfflineState();
  if (!packages.some((record) => record.key === packageKey(docId, revision))) return null;
  return (
    <span className="offline-chip" title="This revision is saved and opens without a network.">
      On this iPad
    </span>
  );
}

/** What is saved on the device, what is downloading, and the update check. */
export function OfflinePanel() {
  const state = useOfflineState();
  const online = useOnline();
  const { packages, activity, waiting, storage } = state;
  const bytes = packages.reduce((total, record) => total + record.bytes, 0);

  return (
    <section aria-label="Saved on this iPad" className="offline-panel">
      <div className="offline-panel__summary">
        <h2>Saved on this iPad</h2>
        <p role="status">
          {packages.length
            ? `${packages.length} ${packages.length === 1 ? "revision" : "revisions"} saved · ${formatBytes(bytes)}`
            : "No manuals saved yet."}
          {state.lastCheckedAt && online ? ` · checked for updates at ${formatTime(state.lastCheckedAt)}` : ""}
          {!online && " · offline: reading the saved copies"}
        </p>
      </div>

      {activity.kind === "checking" && <p className="offline-panel__activity">Checking for new revisions…</p>}
      {activity.kind === "saving" && (
        <div className="offline-panel__activity">
          <p>
            Saving {activity.docId} Revision {activity.revision} ({activity.index + 1} of {activity.total}). You can keep
            reading; the revision already on this iPad stays in use until the new one is ready.
          </p>
          <progress max={activity.total} value={activity.index} />
        </div>
      )}
      {activity.kind === "error" && (
        <p className="offline-panel__error" role="alert">
          {activity.message} The saved copies are unchanged.
        </p>
      )}
      {waiting.length > 0 && activity.kind !== "saving" && (
        <p className="offline-panel__waiting">
          Not saved yet: {waiting.join(", ")}.
          {!state.autoSave && online && " Turn on automatic saving or tap Save now."}
          {!online && " They download when the iPad is back online."}
        </p>
      )}

      <div className="offline-panel__actions">
        <label className="offline-panel__toggle">
          <input checked={state.autoSave} onChange={(event) => setAutoSave(event.target.checked)} type="checkbox" />
          Save new revisions automatically
        </label>
        <button
          className="button button--secondary"
          disabled={!online || activity.kind === "checking" || activity.kind === "saving"}
          onClick={() => void syncOfflineLibrary({ force: true })}
          type="button"
        >
          {waiting.length ? "Save now" : "Check for updates"}
        </button>
      </div>

      {storage && storage.quota > 0 && (
        <p className="offline-panel__storage">
          Storage used by this app: {formatBytes(storage.usage)} of {formatBytes(storage.quota)} available.
          {storage.persisted ? " Saved data is kept by the browser." : ""}
        </p>
      )}
      {isAppleTouchDevice() && !installed() && (
        <p className="offline-panel__install">
          Add this app to the Home Screen (Share, then Add to Home Screen). Safari can clear saved manuals from
          websites after about a week without use; an app on the Home Screen keeps them.
        </p>
      )}
    </section>
  );
}
