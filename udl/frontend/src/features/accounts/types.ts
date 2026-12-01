/** Shapes of the super admin's API (/api/accounts/, /api/demo-access/). */
import type { Role } from "../../app/types";

export interface Account {
  id: number;
  username: string;
  first_name: string;
  last_name: string;
  name: string;
  role: Role;
  role_label: string;
  department: string;
  is_active: boolean;
  /** May open manuals marked as sensitive security information (SSI). */
  ssi_cleared: boolean;
  last_login: string | null;
  date_joined: string;
  /** The super admin's own account: its role and its enabled state cannot be changed here. */
  is_you: boolean;
}

export interface Choice<T extends string = string> {
  value: T;
  label: string;
}

/** GET /api/accounts/ */
export interface AccountList {
  accounts: Account[];
  roles: Choice<Role>[];
  departments: string[];
}

export type DemoMode = "code" | "hidden" | "open";

/** GET and PUT /api/demo-access/ */
export interface DemoSetting {
  mode: DemoMode;
  code: string;
  modes: Choice<DemoMode>[];
  updated_at: string | null;
  updated_by: string | null;
}
