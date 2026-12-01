import { useEffect, useState } from 'react';
import { readSession } from './session';
import type { User } from './session';

const ROLE_LABELS: Record<User['role'], string> = { pilot: 'Pilot', management: 'Management', admin: 'Administrator' };

/** The role as shown to people: "Pilot", "Management" or "Administrator". */
export function roleLabel(role: User['role']): string {
  return ROLE_LABELS[role];
}

/**
 * The name shown for the signed-in account, derived from its identity on display only:
 * "Pilot 100" for pilot P-100, "Management" and "Administrator" for those roles.
 * The stored session and the identity sent with forms and acknowledgments are unchanged.
 */
export function profileName(user: Pick<User, 'employeeId' | 'role'>): string {
  if (user.role !== 'pilot') return ROLE_LABELS[user.role];
  const number = /(\d+)\s*$/.exec(user.employeeId)?.[1];
  return number ? `Pilot ${number}` : 'Pilot';
}

export function welcomeMessage(user: Pick<User, 'employeeId' | 'role'>): string {
  return `Welcome, ${profileName(user)}`;
}

/**
 * The signed-in user, updated as soon as anyone signs in or out (session.ts announces both
 * with "pilot-efb-profile"; "storage" covers another tab), so a previous account's name is
 * never left on screen.
 */
export function useSignedInUser(): User | null {
  const [user, setUser] = useState<User | null>(() => readSession()?.user ?? null);
  useEffect(() => {
    const refresh = () => setUser(readSession()?.user ?? null);
    window.addEventListener('pilot-efb-profile', refresh);
    window.addEventListener('storage', refresh);
    refresh();
    return () => {
      window.removeEventListener('pilot-efb-profile', refresh);
      window.removeEventListener('storage', refresh);
    };
  }, []);
  return user;
}
