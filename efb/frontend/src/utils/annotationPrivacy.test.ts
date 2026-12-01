import { beforeEach, describe, expect, it, vi } from "vitest";

// Sign-in on, as in the real app (VITE_AUTH_MODE=api).
vi.mock("../auth/runtime", () => ({
  AUTH_ENABLED: true,
  MOCK_AUTH: false,
  authHeaders: () => ({}),
  notifyUnauthorized: () => undefined,
}));

const { addAnnotation, allAnnotations, resetAnnotationMemoryForTests, syncAnnotations } = await import("./annotationStore");
const { clearSession, saveSession } = await import("../auth/session");
const { setProfile } = await import("./deviceIdentity");

function signIn(employeeId: string, expiresAt = "2099-01-01T00:00:00Z") {
  saveSession({ token: `t-${employeeId}`, expiresAt, user: { employeeId, displayName: employeeId, role: "pilot", fleet: "fleet_1" } });
  setProfile({ name: employeeId, role: "pilot" });
}

const note = {
  kind: "note" as const, documentId: "FM-S100", revision: 2, topicId: "fm100-t1193", topicNumber: "01.10.1",
  nodeId: "fm100-p10029", start: null, end: null, quote: "", anchorText: "", note: "Pilot A's private note",
};

describe("annotations on a shared iPad, with sign-in on", () => {
  beforeEach(() => {
    resetAnnotationMemoryForTests();
    clearSession();
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false); // offline: changes wait on the device
  });

  it("keeps each pilot's notes, including unsynced ones, to that pilot", async () => {
    signIn("P-100");
    await addAnnotation(note);
    expect(await allAnnotations()).toHaveLength(1);

    signIn("P-200");
    expect(await allAnnotations()).toEqual([]);

    // Pilot B online: only B's (no) changes are sent, never A's pending note.
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    const fetch = vi.fn(async (_url: string, init: RequestInit) =>
      new Response(JSON.stringify({ annotations: [], rejected: [], sent: JSON.parse(String(init.body)) }), {
        status: 200, headers: { "Content-Type": "application/json" },
      }));
    vi.stubGlobal("fetch", fetch);
    await syncAnnotations();
    const sent = JSON.parse(String(fetch.mock.calls[0][1].body)) as { changes: unknown[] };
    expect(sent.changes).toEqual([]);

    signIn("P-100");
    expect((await allAnnotations()).map((a) => a.note)).toEqual(["Pilot A's private note"]);
    vi.unstubAllGlobals();
  });

  it("hides the last pilot's notes after sign-out and attributes nothing new to them", async () => {
    signIn("P-100");
    await addAnnotation(note);
    clearSession();
    expect(await allAnnotations()).toEqual([]);
    await addAnnotation({ ...note, note: "made while signed out" });
    signIn("P-100");
    expect((await allAnnotations()).map((a) => a.note)).toEqual(["Pilot A's private note"]);
  });

  it("keeps a pilot's notes when the session expires, for emergency reading", async () => {
    signIn("P-100");
    await addAnnotation(note);
    signIn("P-100", "2000-01-01T00:00:00Z"); // expired session still on the device
    expect(await allAnnotations()).toHaveLength(1);
  });

  it("does not send notes while signed out", async () => {
    signIn("P-100");
    await addAnnotation(note);
    clearSession();
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    await syncAnnotations();
    expect(fetch).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});
