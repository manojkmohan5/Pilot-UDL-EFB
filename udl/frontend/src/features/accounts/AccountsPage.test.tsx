import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { User } from "../../app/types";
import { AccountsPage } from "./AccountsPage";
import type { Account, AccountList, DemoSetting } from "./types";

const boss: User = { id: 9, username: "super.admin", name: "Super Admin", role: "superadmin", department: "Administration" };
const priya: User = { id: 5, username: "priya.nair", name: "Priya Nair", role: "admin", department: "Content systems" };

const account = (over: Partial<Account>): Account => ({
  id: 3, username: "jordan.chen", first_name: "Jordan", last_name: "Chen", name: "Jordan Chen", role: "reviewer", role_label: "Reviewer",
  department: "Sample Flight Standards", is_active: true, ssi_cleared: true, last_login: null, date_joined: "2026-10-01T10:00:00Z", is_you: false, ...over,
});

const list: AccountList = {
  accounts: [
    account({ id: 9, username: "super.admin", first_name: "Super", last_name: "Admin", name: "Super Admin", role: "superadmin", role_label: "Super admin", department: "Administration", is_you: true }),
    account({}),
    account({ id: 7, username: "old.user", first_name: "Old", last_name: "User", name: "Old User", is_active: false }),
  ],
  roles: [
    { value: "owner", label: "Document owner" },
    { value: "reviewer", label: "Reviewer" },
    { value: "approver", label: "Approver" },
    { value: "admin", label: "Administrator" },
    { value: "superadmin", label: "Super admin" },
  ],
  departments: ["Content systems", "Sample Flight Standards"],
};

const demo: DemoSetting = {
  mode: "code",
  code: "$SAMPLE_INVITE_CODE$",
  modes: [
    { value: "code", label: "Shown after the invitation code" },
    { value: "hidden", label: "Hidden: nobody can unlock them" },
    { value: "open", label: "Shown to everyone, no code" },
  ],
  updated_at: null,
  updated_by: null,
};

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

type Call = { url: string; method: string; body: unknown };

/** A fake server for `user`; it answers what the page asks and records the calls. */
function stub(user: User) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const call = { url: String(input), method: init?.method ?? "GET", body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined };
      calls.push(call);
      const body = call.body as Record<string, unknown> | undefined;
      if (call.url === "/api/auth/me/") return json({ user });
      if (call.url === "/api/accounts/" && call.method === "GET") return json(list);
      if (call.url === "/api/accounts/" && call.method === "POST") {
        if (body?.username === "jordan.chen") return json({ username: ["jordan.chen is already taken. Choose another user ID."] }, 400);
        return json(account({ id: 11, username: String(body?.username), name: `${body?.first_name} ${body?.last_name}`, role_label: "Reviewer" }), 201);
      }
      const patch = call.url.match(/^\/api\/accounts\/(\d+)\/$/);
      if (patch && call.method === "PATCH") {
        const target = list.accounts.find((a) => a.id === Number(patch[1]))!;
        return json({ ...target, ...body, role_label: body?.role === "approver" ? "Approver" : target.role_label });
      }
      if (/^\/api\/accounts\/\d+\/password\/$/.test(call.url)) return json(list.accounts[1]);
      if (call.url === "/api/demo-access/" && call.method === "GET") return json(demo);
      if (call.url === "/api/demo-access/" && call.method === "PUT") {
        return json({ ...demo, ...body, updated_at: "2026-11-02T10:00:00Z", updated_by: "Super Admin" });
      }
      return json({ detail: "Not found." }, 404);
    }),
  );
  return calls;
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/accounts"]}>
        <AccountsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const row = async (name: string) => (await screen.findByRole("rowheader", { name: new RegExp(`^${name}`) })).closest("tr")!;

afterEach(() => vi.unstubAllGlobals());

describe("AccountsPage", () => {
  it("is for the super admin only: anyone else is told so and nothing is asked", async () => {
    const calls = stub(priya);
    renderPage();
    expect(await screen.findByRole("heading", { name: "Only the super admin can manage accounts", level: 1 })).toBeTruthy();
    expect(document.title).toBe("Not available · United Document Library");
    expect(calls.some((c) => c.url.startsWith("/api/accounts/") || c.url.startsWith("/api/demo-access/"))).toBe(false);
  });

  it("lists every account, marks your own and offers no way to disable it", async () => {
    stub(boss);
    renderPage();
    expect(await screen.findByRole("heading", { name: "Accounts and access", level: 1 })).toBeTruthy();
    expect(document.title).toBe("Accounts and access · United Document Library");
    const mine = await row("Super Admin");
    expect(within(mine).getByText("(you)")).toBeTruthy();
    expect(within(mine).queryByRole("button", { name: /^Disable/ })).toBeNull();
    const jordan = await row("Jordan Chen");
    expect(within(jordan).getByText("Enabled")).toBeTruthy();
    expect(within(jordan).getByRole("button", { name: "Disable jordan.chen" })).toBeTruthy();
    const old = await row("Old User");
    expect(within(old).getByText("Disabled")).toBeTruthy();
    expect(within(old).getByRole("button", { name: "Enable old.user" })).toBeTruthy();
  });

  it("creates an account, naming each field to fix first", async () => {
    const calls = stub(boss);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "New account" }));
    const dialog = screen.getByRole("dialog", { name: "New account" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create account" }));
    expect(within(dialog).getByRole("alert").textContent).toBe("Check the user ID, the first name, the last name, the password.");
    const user = within(dialog).getByLabelText("User ID");
    expect(document.activeElement).toBe(user);
    expect(user.getAttribute("aria-invalid")).toBe("true");
    expect(document.getElementById(user.getAttribute("aria-describedby")!.split(" ")[1])?.textContent).toBe(
      "Give the user ID people sign in with, for example jordan.chen.",
    );

    fireEvent.change(user, { target: { value: "maria.lopez" } });
    fireEvent.change(within(dialog).getByLabelText("First name"), { target: { value: "Maria" } });
    fireEvent.change(within(dialog).getByLabelText("Last name"), { target: { value: "Lopez" } });
    fireEvent.change(within(dialog).getByLabelText("Role"), { target: { value: "reviewer" } });
    fireEvent.change(within(dialog).getByLabelText("Department"), { target: { value: "Sample Flight Standards" } });
    fireEvent.change(within(dialog).getByLabelText("Password"), { target: { value: "Long-enough-pass-2026" } });
    fireEvent.change(within(dialog).getByLabelText("Password again"), { target: { value: "Long-enough-pass-2025" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create account" }));
    expect(within(dialog).getByRole("alert").textContent).toBe("Check the password again.");

    fireEvent.change(within(dialog).getByLabelText("Password again"), { target: { value: "Long-enough-pass-2026" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Created maria.lopez, Reviewer. They can sign in with this user ID and password now.")).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      username: "maria.lopez", first_name: "Maria", last_name: "Lopez", role: "reviewer", department: "Sample Flight Standards", password: "Long-enough-pass-2026",
      ssi_cleared: false, // a new account is not cleared for SSI unless the box is ticked
    });
    expect(screen.queryByRole("dialog", { name: "New account" })).toBeNull();
  });

  it("puts the server's reason on the field it is about", async () => {
    stub(boss);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "New account" }));
    const dialog = screen.getByRole("dialog", { name: "New account" });
    for (const [label, value] of [["User ID", "jordan.chen"], ["First name", "Jordan"], ["Last name", "Chen"], ["Password", "Long-enough-pass-2026"], ["Password again", "Long-enough-pass-2026"]]) {
      fireEvent.change(within(dialog).getByLabelText(label), { target: { value } });
    }
    fireEvent.click(within(dialog).getByRole("button", { name: "Create account" }));
    expect((await within(dialog).findByRole("alert")).textContent).toBe("Check the user ID.");
    expect(within(dialog).getByText("jordan.chen is already taken. Choose another user ID.")).toBeTruthy();
    expect(document.activeElement).toBe(within(dialog).getByLabelText("User ID"));
  });

  it("disables an account after asking, and enables one at once", async () => {
    const calls = stub(boss);
    renderPage();
    fireEvent.click(within(await row("Jordan Chen")).getByRole("button", { name: "Disable jordan.chen" }));
    const dialog = screen.getByRole("dialog", { name: "Disable jordan.chen?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Disable jordan.chen" }));
    expect(await screen.findByText("jordan.chen is disabled. They can no longer sign in.")).toBeTruthy();
    fireEvent.click(within(await row("Old User")).getByRole("button", { name: "Enable old.user" }));
    expect(await screen.findByText("old.user is enabled. They can sign in again.")).toBeTruthy();
    expect(calls.filter((c) => c.method === "PATCH").map((c) => [c.url, c.body])).toEqual([
      ["/api/accounts/3/", { is_active: false }],
      ["/api/accounts/7/", { is_active: true }],
    ]);
  });

  it("changes a role, sending only what changed; your own role stays as it is", async () => {
    const calls = stub(boss);
    renderPage();
    fireEvent.click(within(await row("Jordan Chen")).getByRole("button", { name: "Edit jordan.chen" }));
    const dialog = screen.getByRole("dialog", { name: "Edit jordan.chen" });
    fireEvent.change(within(dialog).getByLabelText("Role"), { target: { value: "approver" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved jordan.chen: Jordan Chen, Approver.")).toBeTruthy();
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ role: "approver" });

    fireEvent.click(within(await row("Super Admin")).getByRole("button", { name: "Edit super.admin" }));
    const mine = screen.getByRole("dialog", { name: "Edit super.admin" });
    expect(within(mine).getByLabelText("Role")).toHaveProperty("disabled", true);
    expect(within(mine).getByText("You cannot change your own role. Another super admin can.")).toBeTruthy();
  });

  it("shows who is cleared for SSI, and clears a person with the Edit dialog; nobody changes their own", async () => {
    const calls = stub(boss);
    renderPage();
    expect(await screen.findByRole("columnheader", { name: "SSI access" })).toBeTruthy();
    expect(within(await row("Jordan Chen")).getByText("Cleared")).toBeTruthy();
    fireEvent.click(within(await row("Jordan Chen")).getByRole("button", { name: "Edit jordan.chen" }));
    const dialog = screen.getByRole("dialog", { name: "Edit jordan.chen" });
    fireEvent.click(within(dialog).getByLabelText("Cleared for SSI"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ ssi_cleared: false }));

    fireEvent.click(within(await row("Super Admin")).getByRole("button", { name: "Edit super.admin" }));
    const mine = screen.getByRole("dialog", { name: "Edit super.admin" });
    expect(within(mine).getByLabelText("Cleared for SSI")).toHaveProperty("disabled", true);
    expect(within(mine).getByText("You cannot change your own SSI clearance. Another super admin can.")).toBeTruthy();
  });

  it("sets a password once it is typed the same twice", async () => {
    const calls = stub(boss);
    renderPage();
    fireEvent.click(within(await row("Jordan Chen")).getByRole("button", { name: "Set password for jordan.chen" }));
    const dialog = screen.getByRole("dialog", { name: "Set a password for jordan.chen" });
    fireEvent.change(within(dialog).getByLabelText("New password"), { target: { value: "Another-long-pass-26" } });
    fireEvent.change(within(dialog).getByLabelText("New password again"), { target: { value: "Another-long-pass" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Set password" }));
    expect(within(dialog).getByText("The two passwords are not the same. Type the password again.")).toBeTruthy();
    fireEvent.change(within(dialog).getByLabelText("New password again"), { target: { value: "Another-long-pass-26" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Set password" }));
    expect(await screen.findByText("New password set for jordan.chen. Their other sessions are signed out.")).toBeTruthy();
    expect(calls.find((c) => c.url.endsWith("/password/"))?.body).toEqual({ password: "Another-long-pass-26" });
  });

  it("decides how the sign-in page offers the demo accounts", async () => {
    const calls = stub(boss);
    renderPage();
    const code = await screen.findByLabelText("Invitation code");
    expect(code).toHaveProperty("value", "$SAMPLE_INVITE_CODE$");
    expect(screen.getByLabelText("Shown after the invitation code")).toHaveProperty("checked", true);
    expect(screen.getByText("Not changed here yet: the code comes from the server's settings.")).toBeTruthy();

    fireEvent.change(code, { target: { value: "abc" } });
    fireEvent.click(screen.getByRole("button", { name: "Save demo access" }));
    expect(screen.getByText("Give an invitation code of 6 to 200 characters, or choose another option for the demo accounts.")).toBeTruthy();
    expect(document.activeElement).toBe(code);
    expect(calls.some((c) => c.method === "PUT")).toBe(false);

    fireEvent.change(code, { target: { value: "NEW-CODE-2026" } });
    fireEvent.click(screen.getByRole("button", { name: "Save demo access" }));
    expect(await screen.findByText("Saved. Every device is asked for the new invitation code.")).toBeTruthy();
    expect(await screen.findByText(/^Last changed by Super Admin/)).toBeTruthy();

    fireEvent.click(screen.getByLabelText("Hidden: nobody can unlock them"));
    fireEvent.click(screen.getByRole("button", { name: "Save demo access" }));
    expect(await screen.findByText("Saved.")).toBeTruthy();
    expect(calls.filter((c) => c.method === "PUT").map((c) => c.body)).toEqual([
      { mode: "code", code: "NEW-CODE-2026" },
      { mode: "hidden", code: "NEW-CODE-2026" },
    ]);
  });
});
