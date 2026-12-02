/**
 * The connection to United Document Library, the admin portal (Team A). This app's server collects
 * the consumer key UDL's administrator sends it, then picks up the released manuals by itself; this
 * panel says where that stands: waiting for the key, connected with it, or refused. It shows the
 * key's fingerprint, which UDL's Distribution page shows too, never the key.
 *
 * Reads the pilot app's own /api/integration/status/ (signed in): every 3 seconds until manuals
 * arrive, every 15 seconds after or while the server cannot be reached. When new revisions are
 * installed it reloads the library and saves them for offline reading. Shows nothing when the
 * integration is off or nobody is signed in.
 */
import { useEffect, useRef, useState } from "react";
import { authHeaders } from "../auth/runtime";
import { API_BASE_URL } from "../config/dataSource";
import { syncOfflineLibrary } from "../offline/offlinePackages";

export interface UdlConnectionState {
  state: "waiting" | "connected" | "refused";
  /** The server may collect a key from UDL (both servers share the pairing secret). */
  paired: boolean;
  consumer: string | null;
  fingerprint: string | null;
  sentBy: string | null;
  collectedAt: string | null;
}

interface IntegrationStatus {
  connection: UdlConnectionState;
  packages: Partial<Record<"offered" | "installed" | "failed", number>>;
  lastEventsPoll: string | null;
}

const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

function describe({ state, paired, consumer, fingerprint, sentBy, collectedAt }: UdlConnectionState): [string, string] {
  if (state === "connected") {
    return [
      "Connected",
      `${consumer ? `as ${consumer} ` : ""}with key ${fingerprint}${sentBy ? `, sent by ${sentBy}` : ""}${
        collectedAt ? ` and collected at ${clock(collectedAt)}` : ""
      }.`,
    ];
  }
  if (state === "refused") {
    return [
      "Key refused.",
      `United Document Library no longer accepts key ${fingerprint}; it may have been deactivated. This app takes the next key UDL sends.`,
    ];
  }
  return [
    "Waiting for the consumer key.",
    paired
      ? "An administrator sends it from United Document Library: Distribution, New consumer, Send this key to Pilot EFB. Manuals then arrive by themselves."
      : "This server has no consumer key for United Document Library.",
  ];
}

export function UdlConnection({ onInstalled, onChange }: { onInstalled?: () => void; onChange?: () => void }) {
  const [status, setStatus] = useState<IntegrationStatus>();
  const installed = useRef<number | undefined>(undefined);
  const notify = useRef(onInstalled);
  notify.current = onInstalled;
  // onChange: the server's package counts or its last events poll moved since the previous answer.
  const changed = useRef(onChange);
  changed.current = onChange;
  const seen = useRef<string | undefined>(undefined);

  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    const load = async () => {
      let next: IntegrationStatus | undefined;
      let stop = false;
      try {
        const response = await fetch(`${API_BASE_URL}/api/integration/status/`, {
          headers: { Accept: "application/json", ...authHeaders() },
        });
        if (response.ok) next = (await response.json()) as IntegrationStatus;
        else stop = response.status === 401 || response.status === 403; // signed out, or no integration here
      } catch {
        // Offline: keep what is shown and try again.
      }
      if (!active) return;
      if (next || stop) setStatus(next);
      const count = next?.packages.installed ?? installed.current ?? 0;
      if (next && installed.current !== undefined && count > installed.current) {
        notify.current?.();
        void syncOfflineLibrary();
      }
      if (next) {
        installed.current = count;
        const signature = JSON.stringify([next.packages, next.lastEventsPoll]);
        if (seen.current !== undefined && signature !== seen.current) changed.current?.();
        seen.current = signature;
      }
      // Quickly while the key or the first manuals are on their way; slowly once they are here, or offline.
      const soon = next !== undefined && !(next.connection.state === "connected" && count > 0);
      if (!stop) timer = window.setTimeout(load, soon ? 3_000 : 15_000);
    };
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, []);

  if (!status) return null;
  const [word, text] = describe(status.connection);
  const count = status.packages.installed ?? 0;
  return (
    <section aria-labelledby="udl-connection-title" className="udl-connection" data-state={status.connection.state}>
      <h2 id="udl-connection-title">United Document Library</h2>
      <p role="status">
        <strong>{word}</strong> {text}
      </p>
      {status.connection.state === "connected" && (
        <p className="udl-connection__detail">
          {count === 0
            ? "No revisions received yet. They arrive by themselves once United Document Library releases them to this app."
            : `${count} ${count === 1 ? "revision" : "revisions"} received from United Document Library.`}
          {status.lastEventsPoll ? ` Last checked ${clock(status.lastEventsPoll)}.` : ""}
        </p>
      )}
    </section>
  );
}
