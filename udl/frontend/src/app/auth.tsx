import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { api } from "./api";
import { SignIn } from "./SignIn";
import type { Role, User } from "./types";

export const ME_KEY = ["me"] as const;
export const DEMO_KEY = ["demo"] as const;

export interface DemoAccount {
  username: string;
  name: string;
  role: Role;
  role_label: string;
}

/** GET /api/auth/demo/: the demo accounts, only on a device that may see them; otherwise `invite` says
 * whether the invitation code would unlock them (false: the super admin has hidden them). */
export type DemoAccess = { unlocked: false; invite: boolean } | { unlocked: true; accounts: DemoAccount[]; password: string };

interface MeResponse {
  user: User | null;
}

export function useMe() {
  return useQuery({
    queryKey: ME_KEY,
    queryFn: () => api<MeResponse>("/api/auth/me/"),
    staleTime: 5 * 60_000,
    refetchInterval: false,
  });
}

export function useDemoAccess() {
  return useQuery({
    queryKey: DEMO_KEY,
    queryFn: () => api<DemoAccess>("/api/auth/demo/"),
    staleTime: 5 * 60_000,
    refetchInterval: false,
  });
}

/** Give the invitation code; on success this device shows the demo accounts from now on. */
export function useUnlockDemo() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (code: string) => api<DemoAccess>("/api/auth/demo/unlock/", { method: "POST", body: { code } }),
    onSuccess: (data) => queryClient.setQueryData(DEMO_KEY, data),
  });
}

/** Start over for another user: drop every cached query except "me", then set "me". The mounted
 * useMe observers stay attached to that query, so the screen follows at once; clear() would detach
 * them and leave the previous screen up until a reload. */
function switchUser(queryClient: QueryClient, me: MeResponse) {
  queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== ME_KEY[0] });
  queryClient.setQueryData<MeResponse>(ME_KEY, me);
}

export function useLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (credentials: { username: string; password: string }) =>
      api<MeResponse>("/api/auth/login/", { method: "POST", body: credentials }),
    onSuccess: (data) => switchUser(queryClient, data),
  });
}

export function useLogout() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => api<void>("/api/auth/logout/", { method: "POST" }),
    onSuccess: () => switchUser(queryClient, { user: null }),
  });
}

/** Renders children for a signed-in user, the sign-in form otherwise. */
export function RequireAuth({ children }: { children: (user: User) => ReactNode }) {
  const me = useMe();
  if (me.isPending) {
    return (
      <p className="page-status" role="status">
        Loading…
      </p>
    );
  }
  if (me.isError) {
    return (
      <p className="page-status" role="alert">
        United Document Library cannot reach the server. Check that the backend is running, then reload.
      </p>
    );
  }
  if (!me.data.user) return <SignIn />;
  return <>{children(me.data.user)}</>;
}
