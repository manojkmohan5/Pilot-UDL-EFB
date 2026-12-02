/**
 * Releases from the admin portal (Team A): new-revision alerts and manuals
 * waiting for the pilot to download (spec 5.1 and 5.2).
 *
 * Reads the pilot app's own /api/integration/ endpoints, which already apply
 * fleet access on the server. Shows nothing when the integration is off,
 * the user is signed out or the server cannot be reached: reading never
 * depends on it.
 */
import { useCallback, useEffect, useState } from "react";
import { API_BASE_URL } from "../config/dataSource";
import { authHeaders } from "../auth/runtime";
import { formatDate } from "../utils/formatDate";

export interface IntegrationPackage {
  revisionId: number;
  docId: string;
  revision: number;
  title: string;
  label: string;
  effectiveDate: string | null;
  download: string;
  status: "offered" | "installed" | "failed";
  error: string | null;
}

export interface IntegrationEvent {
  localId: number;
  type: "published" | "scheduled" | "in_force";
  docId: string;
  revision: number;
  label: string;
  effectiveDate: string | null;
  at: string;
}

const EVENT_TEXT: Record<IntegrationEvent["type"], string> = {
  published: "Published and in force",
  scheduled: "Scheduled",
  in_force: "Now in force",
};

async function getJson<T>(path: string): Promise<T | undefined> {
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, { headers: { Accept: "application/json", ...authHeaders() } });
    return response.ok ? ((await response.json()) as T) : undefined;
  } catch {
    return undefined;
  }
}

export function AdminPortalReleases({ onInstalled, refreshKey = 0 }: { onInstalled?: () => void; refreshKey?: number }) {
  const [packages, setPackages] = useState<IntegrationPackage[]>();
  const [events, setEvents] = useState<IntegrationEvent[]>([]);
  const [busy, setBusy] = useState<number>();
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    const [p, e] = await Promise.all([
      getJson<{ packages: IntegrationPackage[] }>("/api/integration/packages/"),
      getJson<{ events: IntegrationEvent[] }>("/api/integration/events/"),
    ]);
    // A reload that fails (offline, server busy) keeps what is already shown; the next one tries again.
    if (p) setPackages(p.packages);
    if (e) setEvents(e.events);
  }, []);

  // On mount, and again whenever the library's connection check sees new data (refreshKey, from UdlConnection).
  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  if (!packages) return null;
  const waiting = packages.filter((entry) => entry.download === "user" && entry.status !== "installed");
  const alerts = events.slice(0, 5);
  if (waiting.length === 0 && alerts.length === 0) return null;

  const download = async (entry: IntegrationPackage) => {
    setBusy(entry.revisionId);
    setMessage("");
    try {
      const response = await fetch(`${API_BASE_URL}/api/integration/packages/${entry.revisionId}/download/`, {
        method: "POST",
        headers: { Accept: "application/json", ...authHeaders() },
      });
      setMessage(
        response.ok
          ? `${entry.docId} ${entry.label || `Rev ${entry.revision}`} is now in your library.`
          : response.status === 409
            ? "The library is updating from the admin portal. Try again in a minute."
            : response.status === 503
            ? "The admin portal could not be reached. Try again later."
            : `${entry.docId} could not be installed. Try again later.`,
      );
      if (response.ok) onInstalled?.();
    } catch {
      setMessage("You are offline. Download it when you are back online.");
    } finally {
      setBusy(undefined);
      void load();
    }
  };

  return (
    <section aria-labelledby="releases-heading" className="admin-portal-releases">
      <h2 id="releases-heading">New releases</h2>
      {alerts.length > 0 && (
        <ul aria-label="Revision alerts" className="admin-portal-releases__alerts">
          {alerts.map((event) => (
            <li key={event.localId}>
              <strong>{event.docId} {event.label || `Rev ${event.revision}`}</strong>{" "}
              {EVENT_TEXT[event.type]}
              {event.effectiveDate && event.type === "scheduled" ? `, takes effect ${formatDate(event.effectiveDate)}` : ""}
            </li>
          ))}
        </ul>
      )}
      {waiting.length > 0 && (
        <ul aria-label="Ready to download" className="admin-portal-releases__downloads">
          {waiting.map((entry) => (
            <li key={entry.revisionId}>
              <span>
                <strong>{entry.title || entry.docId}</strong> {entry.label || `Rev ${entry.revision}`}
                {entry.status === "failed" && " · last attempt failed"}
              </span>
              <button
                className="button button--secondary"
                disabled={busy !== undefined}
                onClick={() => void download(entry)}
                type="button"
              >
                {busy === entry.revisionId ? "Downloading…" : "Download"}
              </button>
            </li>
          ))}
        </ul>
      )}
      {message && <p role="status">{message}</p>}
    </section>
  );
}
