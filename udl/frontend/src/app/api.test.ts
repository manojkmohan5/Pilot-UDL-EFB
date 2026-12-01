import { afterEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, messageFrom } from "./api";

function respond(status: number, body: unknown) {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    document.cookie = "csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  });

  it("sends JSON and the CSRF token on writes", async () => {
    document.cookie = "csrftoken=abc123";
    const fetchMock = vi.fn().mockResolvedValue(respond(200, { ok: true }));
    vi.stubGlobal("fetch", fetchMock);

    await api("/api/auth/login/", { method: "POST", body: { username: "u", password: "p" } });

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = init.headers as Record<string, string>;
    expect(headers["X-CSRFToken"]).toBe("abc123");
    expect(headers["Content-Type"]).toBe("application/json");
    expect(init.credentials).toBe("same-origin");
    expect(init.body).toBe(JSON.stringify({ username: "u", password: "p" }));
  });

  it("throws an ApiError carrying the server's message", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(respond(403, { detail: "Only approvers can publish." })));
    const failure = await api("/api/x/", { method: "POST" }).catch((e: unknown) => e);
    expect(failure).toBeInstanceOf(ApiError);
    expect(failure).toMatchObject({ status: 403, message: "Only approvers can publish." });
  });

  it("returns undefined for 204 and parses JSON otherwise", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(respond(204, undefined)).mockResolvedValueOnce(respond(200, [1, 2])));
    expect(await api("/api/auth/logout/", { method: "POST" })).toBeUndefined();
    expect(await api<number[]>("/api/list/")).toEqual([1, 2]);
  });

  it("names the field in a validation error", () => {
    expect(messageFrom({ effective_date: ["Enter a valid date."] })).toBe("effective_date: Enter a valid date.");
    expect(messageFrom({ non_field_errors: ["Nope"] })).toBe("Nope");
    expect(messageFrom("text")).toBeNull();
  });
});
