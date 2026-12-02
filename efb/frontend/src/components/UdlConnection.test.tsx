import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { syncOfflineLibrary } from "../offline/offlinePackages";
import { UdlConnection, type UdlConnectionState } from "./UdlConnection";

vi.mock("../offline/offlinePackages", () => ({ syncOfflineLibrary: vi.fn(() => Promise.resolve()) }));

const connected: UdlConnectionState = {
  state: "connected", paired: true, consumer: "Pilot EFB", fingerprint: "3F9A 12C0", sentBy: "Priya Nair", collectedAt: "2026-12-02T16:42:00Z",
};
const waiting: UdlConnectionState = { state: "waiting", paired: true, consumer: null, fingerprint: null, sentBy: null, collectedAt: null };
const status = (connection: UdlConnectionState, installed = 0) => ({ connection, packages: { installed, offered: 0, failed: 0 }, lastEventsPoll: null });
const answer = (body: unknown, code = 200) => Promise.resolve(new Response(JSON.stringify(body), { status: code }));
const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

describe("United Document Library connection", () => {
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("waits for the key, then shows it by fingerprint and reloads the library as manuals arrive", async () => {
    vi.useFakeTimers();
    const answers = [status(waiting), status(connected), status(connected, 11)];
    vi.stubGlobal("fetch", vi.fn(() => answer(answers.length > 1 ? answers.shift() : answers[0])));
    const reload = vi.fn();
    render(<UdlConnection onInstalled={reload} />);

    await tick(0);
    expect(screen.getByRole("status").textContent).toMatch(/^Waiting for the consumer key\. An administrator sends it/);
    await tick(3000);
    expect(screen.getByRole("status").textContent).toMatch(
      /^Connected as Pilot EFB with key 3F9A 12C0, sent by Priya Nair and collected at \d{1,2}:\d{2}/,
    );
    expect(screen.getByText(/^No revisions received yet\. They arrive by themselves/)).toBeTruthy();
    expect(reload).not.toHaveBeenCalled();
    await tick(3000);
    expect(reload).toHaveBeenCalledTimes(1);
    expect(syncOfflineLibrary).toHaveBeenCalled();
    expect(screen.getByText("11 revisions received from United Document Library.")).toBeTruthy();
  });

  it("says when UDL refuses the key", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn(() => answer(status({ ...connected, state: "refused" }))));
    render(<UdlConnection />);
    await tick(0);
    expect(screen.getByRole("status").textContent).toMatch(/^Key refused\. United Document Library no longer accepts key 3F9A 12C0/);
  });

  it("asks only every 15 seconds while the server cannot be reached", async () => {
    vi.useFakeTimers();
    const fetch = vi.fn(() => Promise.reject(new TypeError("Failed to fetch")));
    vi.stubGlobal("fetch", fetch);
    render(<UdlConnection />);
    await tick(14_000);
    expect(fetch).toHaveBeenCalledTimes(1);
    await tick(1_000);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("shows nothing and stops asking when the integration is off", async () => {
    vi.useFakeTimers();
    const fetch = vi.fn(() => answer({ error: { code: "FEATURE_DISABLED" } }, 403));
    vi.stubGlobal("fetch", fetch);
    const { container } = render(<UdlConnection />);
    await tick(10_000);
    expect(container.innerHTML).toBe("");
    expect(fetch).toHaveBeenCalledTimes(1);
  });
  it("tells the library when the server's counts or last events poll change, never on the first answer", async () => {
    vi.useFakeTimers();
    const at = (lastEventsPoll: string | null, installed = 11) => ({ ...status(connected, installed), lastEventsPoll });
    const answers = [at("2026-12-01T22:00:00Z"), at("2026-12-01T22:00:00Z"), at("2026-12-01T22:00:30Z"), at("2026-12-01T22:00:30Z", 12)];
    vi.stubGlobal("fetch", vi.fn(() => answer(answers.length > 1 ? answers.shift() : answers[0])));
    const changed = vi.fn();
    render(<UdlConnection onChange={changed} />);
    await tick(0);
    expect(changed).not.toHaveBeenCalled(); // first answer: nothing to compare with
    await tick(15_000);
    expect(changed).not.toHaveBeenCalled(); // same poll, same counts
    await tick(15_000);
    expect(changed).toHaveBeenCalledTimes(1); // a new events poll
    await tick(15_000);
    expect(changed).toHaveBeenCalledTimes(2); // an install
  });
});
