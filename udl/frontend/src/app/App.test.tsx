import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import type { Document, User } from "./types";
import { revision } from "../features/release/testing";

const alex: User = { id: 1, username: "alex.rivera", name: "Alex Rivera", role: "owner", department: "Sample Flight Standards" };
const priya: User = { id: 5, username: "priya.nair", name: "Priya Nair", role: "admin", department: "Content systems" };
const boss: User = { id: 9, username: "super.admin", name: "Super Admin", role: "superadmin", department: "Administration" };

const fm: Document = {
  id: 1, doc_id: "FM-S100", title: "Sample Flight Manual - SAMPLE-100", doc_type: "FM", applicability: "SAMPLE-100",
  owner_department: "Sample Flight Standards", format: "xml", owner_contact: alex, tags: [], review_cycle: "", next_review: null, ssi: true,
  downloads_allowed: false, pilot_download: "automatic", in_force: null, upcoming: [], revisions: [revision({ id: 7 })],
};

function json(body: unknown) {
  return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } }));
}

const INVITE = "$SAMPLE_INVITE_CODE$";
const unlocked = {
  unlocked: true,
  password: "pass-udl-dev",
  accounts: [
    { username: "dana.brooks", name: "Dana Brooks", role: "owner", role_label: "Document owner" },
    { username: "jordan.chen", name: "Jordan Chen", role: "reviewer", role_label: "Reviewer" },
  ],
};

function answer(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

/** A fake server. `demo`: whether this device has given the invitation code; `unlockStatus` forces an
 * answer to the code (429, 500) instead of checking it. */
function stubApi(user: User | null, { demo = true, invite = true, unlockStatus }: { demo?: boolean; invite?: boolean; unlockStatus?: number } = {}) {
  let deviceUnlocked = demo;
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      calls.push({ url, body });
      if (url.startsWith("/api/auth/logout/")) return Promise.resolve(new Response(null, { status: 204 }));
      if (url.startsWith("/api/auth/login/")) return json({ user: alex });
      if (url.startsWith("/api/auth/me/")) return json({ user });
      if (url === "/api/auth/demo/unlock/") {
        if (unlockStatus) return answer({ detail: "Request was throttled." }, unlockStatus);
        if (body?.code !== INVITE) return answer({ code: ["That code is not right. Check it with the demonstration host, then try again."] }, 400);
        deviceUnlocked = true;
        return json(unlocked);
      }
      if (url === "/api/auth/demo/") return json(deviceUnlocked ? unlocked : { unlocked: false, invite });
      if (url.startsWith("/api/documents/")) return json([fm]);
      return Promise.resolve(new Response("{}", { status: 404 }));
    }),
  );
  return calls;
}

function renderApp() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<App queryClient={client} />);
}

describe("App", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("names an unknown address as not found, in the page and the tab title", async () => {
    stubApi(alex);
    window.history.pushState({}, "", "/no-such-page");
    try {
      renderApp();
      expect(await screen.findByRole("heading", { name: "Page not found", level: 1 })).toBeTruthy();
      expect(document.title).toBe("Page not found · United Document Library");
    } finally {
      window.history.pushState({}, "", "/"); // the other tests start at the dashboard
    }
  });

  it("shows EFB pickup in the menu to administrators only, and refuses anyone else who opens it", async () => {
    stubApi(priya);
    const admin = renderApp();
    expect(await screen.findByRole("link", { name: "EFB pickup" })).toBeTruthy();
    admin.unmount();

    stubApi(alex);
    window.history.pushState({}, "", "/pickup"); // an owner with the address
    try {
      renderApp();
      expect(await screen.findByRole("heading", { name: "Only administrators can use EFB pickup", level: 1 })).toBeTruthy();
      expect(screen.queryByRole("link", { name: "EFB pickup" })).toBeNull();
      expect(screen.queryByLabelText("Consumer key")).toBeNull();
    } finally {
      window.history.pushState({}, "", "/");
    }
  });

  it("shows Accounts and access to the super admin only, with everything an administrator sees", async () => {
    stubApi(boss);
    const mine = renderApp();
    expect(await screen.findByRole("link", { name: "Accounts and access" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "EFB pickup" })).toBeTruthy();
    expect(screen.getByText("Super admin")).toBeTruthy(); // the role under the name in the top bar
    mine.unmount();

    stubApi(priya);
    renderApp();
    expect(await screen.findByRole("link", { name: "EFB pickup" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Accounts and access" })).toBeNull();
    expect(screen.queryByText("Administration")).toBeNull(); // a menu group with nothing in it is left out
  });

  it("shows no demo accounts and no invitation panel when the super admin has hidden them", async () => {
    const calls = stubApi(null, { demo: false, invite: false });
    renderApp();
    expect(await screen.findByRole("heading", { name: "Sign in to United Document Library", level: 1 })).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.url === "/api/auth/demo/")).toBe(true));
    await new Promise((resolve) => setTimeout(resolve, 50)); // the answer has been rendered
    expect(screen.queryByLabelText("Invitation code")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Demo accounts you can use" })).toBeNull();
  });

  it("shows the sign-in form with labelled fields when nobody is signed in", async () => {
    stubApi(null);
    renderApp();
    expect(await screen.findByRole("heading", { name: "Sign in to United Document Library", level: 1 })).toBeTruthy();
    expect(screen.getByLabelText("Username")).toBeTruthy();
    expect(screen.getByLabelText("Password")).toBeTruthy();
  });

  it("fills the sign-in form from a demo account and moves to Sign in", async () => {
    stubApi(null);
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "jordan.chen, Reviewer" }));
    expect((screen.getByLabelText("Username") as HTMLInputElement).value).toBe("jordan.chen");
    expect((screen.getByLabelText("Password") as HTMLInputElement).value).toBe("pass-udl-dev");
    expect(screen.getByRole("button", { name: "jordan.chen, Reviewer" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: "dana.brooks, Document owner" }).getAttribute("aria-pressed")).toBe("false");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByRole("status").textContent).toBe("Filled in jordan.chen, Reviewer. Select Sign in.");
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "someone.else" } });
    expect(screen.getByRole("button", { name: "jordan.chen, Reviewer" }).getAttribute("aria-pressed")).toBe("false");
    expect(screen.queryByLabelText("Invitation code")).toBeNull(); // this device gave the code before
  });

  it("asks a new device for the invitation code once, then shows the demo accounts", async () => {
    const calls = stubApi(null, { demo: false });
    renderApp();
    expect(await screen.findByRole("heading", { name: "Explore United Document Library — Demo Access", level: 2 })).toBeTruthy();
    expect(screen.getByText("Invitation required")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Demo accounts you can use" })).toBeNull();
    expect(screen.queryByText("pass-udl-dev")).toBeNull(); // no account and no password before the code
    const code = screen.getByLabelText("Invitation code");
    const unlock = screen.getByRole("button", { name: "Unlock Demo Access" });

    fireEvent.click(unlock);
    expect(screen.getByRole("alert").textContent).toBe("Invitation code: enter the code from the demonstration host.");
    expect(code.getAttribute("aria-invalid")).toBe("true");
    expect(code.getAttribute("aria-describedby")).toBe("invite-help invite-error");
    expect(document.activeElement).toBe(code);
    expect(calls.some((c) => c.url === "/api/auth/demo/unlock/")).toBe(false);

    fireEvent.change(code, { target: { value: "WRONG-CODE" } });
    fireEvent.click(unlock);
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Invitation code: That code is not right. Check it with the demonstration host, then try again.",
    );
    expect(document.activeElement).toBe(code);

    fireEvent.change(code, { target: { value: INVITE } });
    fireEvent.click(unlock);
    const heading = await screen.findByRole("heading", { name: "Demo accounts you can use" });
    expect(document.activeElement).toBe(heading); // the panel is gone: continue at the accounts
    expect(screen.queryByLabelText("Invitation code")).toBeNull();
    expect(screen.getByRole("button", { name: "dana.brooks, Document owner" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("Demo access is unlocked on this device. Choose a demo account.");
    expect(calls.filter((c) => c.url === "/api/auth/demo/unlock/").map((c) => c.body)).toEqual([{ code: "WRONG-CODE" }, { code: INVITE }]);
  });

  it("says to wait when the server limits tries, without blaming the code", async () => {
    stubApi(null, { demo: false, unlockStatus: 429 });
    renderApp();
    fireEvent.change(await screen.findByLabelText("Invitation code"), { target: { value: "guess" } });
    fireEvent.click(screen.getByRole("button", { name: "Unlock Demo Access" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Too many tries from this device. Wait a minute, then try the code again.");
    expect(screen.getByLabelText("Invitation code").getAttribute("aria-invalid")).toBeNull();
  });

  it("shows and hides the password on request", async () => {
    stubApi(null);
    renderApp();
    const password = (await screen.findByLabelText("Password")) as HTMLInputElement;
    // One toggle button: its name stays "Show password" and aria-pressed says whether it is on.
    const reveal = screen.getByRole("button", { name: "Show password" });
    fireEvent.click(reveal);
    expect(password.type).toBe("text");
    expect(reveal.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(reveal);
    expect(password.type).toBe("password");
    expect(reveal.getAttribute("aria-pressed")).toBe("false");
  });

  it("renders the shell with landmarks and the dashboard for a signed-in user", async () => {
    stubApi(alex);
    renderApp();
    expect(await screen.findByRole("heading", { name: "Dashboard", level: 1 })).toBeTruthy();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeTruthy();
    expect(screen.getByRole("main")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Dashboard" }).getAttribute("aria-current")).toBe("page");
    expect(await screen.findByRole("link", { name: "Sample Flight Manual - SAMPLE-100" })).toBeTruthy();
    // The counts animate up from 0, but assistive technology reads each final number at once.
    const inForce = within(screen.getByRole("list", { name: "Revision counts" })).getByText("In force").closest("li")!;
    expect(inForce.querySelector(".sr-only")?.textContent).toBe("1");
    // jsdom also counts the page headers inside <main>; browsers make only the site header a banner
    const banner = screen.getAllByRole("banner").find((element) => element.classList.contains("topbar"))!;
    expect(within(banner).getByText("Alex Rivera")).toBeTruthy();
  });

  it("signs out at once, without a reload", async () => {
    stubApi(alex);
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign in to United Document Library", level: 1 })).toBeTruthy();
  });

  it("signs in at once, without a reload", async () => {
    stubApi(null);
    renderApp();
    fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "alex.rivera" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "pass-udl-dev" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Dashboard", level: 1 })).toBeTruthy();
  });
});
