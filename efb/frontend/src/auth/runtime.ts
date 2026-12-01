import { readSession, isExpired } from './session';
export const AUTH_ENABLED = import.meta.env.VITE_AUTH_MODE === 'mock' || import.meta.env.VITE_AUTH_MODE === 'api';
export const MOCK_AUTH = import.meta.env.DEV && import.meta.env.VITE_AUTH_MODE === 'mock';
export function authHeaders(): Record<string, string> {
  const session = readSession();
  // Demo tokens must never reach the team's real backend.
  return AUTH_ENABLED && !MOCK_AUTH && session && !isExpired(session) ? { Authorization: `Token ${session.token}` } : {};
}
// A demo session is never sent to the API, so a 401 says nothing about it:
// signing the demo user out would only send them back to the sign-in page.
export function notifyUnauthorized(): void { if (!MOCK_AUTH) window.dispatchEvent(new Event('efb-auth-expired')); }
