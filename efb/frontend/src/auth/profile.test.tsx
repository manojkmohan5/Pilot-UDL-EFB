import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LibraryHero } from '../components/LibraryHero';
import { profileName, roleLabel, welcomeMessage } from './profile';
import { clearSession, saveSession } from './session';
import type { User } from './session';

vi.mock('./runtime', () => ({ AUTH_ENABLED: true }));

const ACCOUNTS: [User, string][] = [
  [{ employeeId: 'P-100', displayName: 'P-100', role: 'pilot', fleet: 'fleet_1' }, 'Welcome, Pilot 100'],
  [{ employeeId: 'P-200', displayName: 'P-200', role: 'pilot', fleet: 'fleet_2' }, 'Welcome, Pilot 200'],
  [{ employeeId: 'M-001', displayName: 'M-001', role: 'management', fleet: 'all' }, 'Welcome, Management'],
  [{ employeeId: 'A-001', displayName: 'A-001', role: 'admin', fleet: 'all' }, 'Welcome, Administrator'],
];
const sessionFor = (user: User) => ({ token: `t-${user.employeeId}`, expiresAt: '2999-01-01T00:00:00Z', user });

beforeEach(() => {
  const data = new Map<string, string>();
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => data.set(key, value),
    removeItem: (key: string) => data.delete(key),
  });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe('profile names', () => {
  it.each(ACCOUNTS)('%o is greeted exactly', (user, message) => {
    expect(welcomeMessage(user)).toBe(message);
  });

  it('labels roles for people', () => {
    expect(['pilot', 'management', 'admin'].map((role) => roleLabel(role as User['role']))).toEqual(['Pilot', 'Management', 'Administrator']);
  });

  it('falls back to the role when a pilot ID has no number', () => {
    expect(profileName({ employeeId: 'PILOT', role: 'pilot' })).toBe('Pilot');
  });
});

describe('library welcome', () => {
  it('shows the time-of-day greeting when nobody is signed in', () => {
    render(<LibraryHero />);
    expect(screen.queryByText(/^Welcome,/)).toBeNull();
    expect(screen.getByText(/^Good (morning|afternoon|evening)$/)).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Document library' })).toBeTruthy();
  });

  it.each(ACCOUNTS)('greets the signed-in account %o, including a restored session', (user, message) => {
    saveSession(sessionFor(user)); // stored before the page renders, as after a refresh
    render(<LibraryHero />);
    // The personalized greeting replaces the time-of-day greeting; the heading is unchanged.
    expect(screen.getByText(message).className).toBe('library-hero__greeting');
    expect(screen.queryByText(/^Good (morning|afternoon|evening)$/)).toBeNull();
    expect(screen.getByRole('heading', { name: 'Document library' })).toBeTruthy();
    expect(screen.getByText('Choose a manual revision to read.')).toBeTruthy();
  });

  it('switches immediately between accounts and never shows the previous name', () => {
    saveSession(sessionFor(ACCOUNTS[0][0]));
    render(<LibraryHero />);
    expect(screen.getByText('Welcome, Pilot 100')).toBeTruthy();

    act(() => { clearSession(); });
    expect(screen.queryByText(/^Welcome,/)).toBeNull();
    expect(screen.getByText(/^Good (morning|afternoon|evening)$/)).toBeTruthy();

    act(() => { saveSession(sessionFor(ACCOUNTS[3][0])); });
    expect(screen.getByText('Welcome, Administrator')).toBeTruthy();
    expect(screen.queryByText('Welcome, Pilot 100')).toBeNull();

    act(() => { saveSession(sessionFor(ACCOUNTS[1][0])); });
    expect(screen.getByText('Welcome, Pilot 200')).toBeTruthy();
    expect(screen.queryByText('Welcome, Administrator')).toBeNull();
  });
});
