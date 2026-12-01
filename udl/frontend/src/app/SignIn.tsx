import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError } from "./api";
import { useDemoAccess, useLogin, useUnlockDemo, type DemoAccount } from "./auth";
import { Icon } from "./Icon";
import { LogoMark } from "./Logo";
import { usePageTitle } from "./pageTitle";
import { applyTheme, nextTheme, readTheme, THEME_LABEL, type Theme } from "./theme";
import "./signin.css";

const initials = (name: string) =>
  name
    .split(/\s+/)
    .map((part) => part[0] ?? "")
    .join("")
    .slice(0, 2)
    .toUpperCase();

const INVITE_EMPTY = "Invitation code: enter the code from the demonstration host.";

/** What went wrong with the code, in words that say what to do; `field` when it is about the code. */
function inviteProblem(error: Error): { text: string; field: boolean } {
  if (error instanceof ApiError && error.status === 400) {
    const messages = (error.body as { code?: unknown } | null)?.code;
    const text = Array.isArray(messages) && typeof messages[0] === "string" ? messages[0] : error.message;
    return { text: `Invitation code: ${text}`, field: true };
  }
  if (error instanceof ApiError && error.status === 429) {
    return { text: "Too many tries from this device. Wait a minute, then try the code again.", field: false };
  }
  return { text: "Could not check the code. Check that you are online and the server is running, then try again.", field: false };
}

/** Before the demo accounts show on a device: the invitation code, asked once. The server checks it and
 * marks the device, so the next visit goes straight to the accounts. */
function InvitePanel() {
  const unlock = useUnlockDemo();
  const [code, setCode] = useState("");
  const [problem, setProblem] = useState<{ text: string; field: boolean; n: number } | null>(null);
  const field = useRef<HTMLInputElement>(null);
  const fail = (text: string, onField: boolean) => {
    setProblem((p) => ({ text, field: onField, n: (p?.n ?? 0) + 1 }));
    if (onField) field.current?.focus();
  };

  return (
    <section className="signin-demo signin-invite" aria-labelledby="signin-invite-title">
      <div className="signin-invite-head">
        <Icon name="info" />
        <div>
          <p className="signin-eyebrow">Invitation required</p>
          <h2 id="signin-invite-title">Explore United Document Library — Demo Access</h2>
        </div>
      </div>
      <p className="signin-demo-help" id="invite-help">
        Enter the invitation code supplied by the United Document Library demonstration host. The server checks it, and this device remembers
        it, so you enter it only once.
      </p>
      <form
        className="signin-invite-form"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          if (unlock.isPending) return;
          if (!code.trim()) {
            fail(INVITE_EMPTY, true);
            return;
          }
          setProblem(null);
          unlock.mutate(code, {
            onError: (error) => {
              const { text, field: onField } = inviteProblem(error);
              fail(text, onField);
            },
          });
        }}
      >
        <label htmlFor="invite-code">Invitation code</label>
        <div className="signin-invite-row">
          <input
            id="invite-code"
            ref={field}
            value={code}
            autoComplete="off"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            readOnly={unlock.isPending}
            aria-describedby={problem?.field ? "invite-help invite-error" : "invite-help"}
            aria-invalid={problem?.field ? true : undefined}
            onChange={(event) => {
              setCode(event.target.value);
              setProblem(null);
            }}
          />
          <button type="submit" className="signin-invite-submit" aria-disabled={unlock.isPending}>
            {unlock.isPending ? "Checking…" : "Unlock Demo Access"}
          </button>
        </div>
        {problem && (
          <p key={problem.n} id="invite-error" className="form-error" role="alert">
            {problem.text}
          </p>
        )}
      </form>
    </section>
  );
}

export function SignIn() {
  usePageTitle("Sign in");
  const login = useLogin();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  const [theme, setTheme] = useState<Theme>(readTheme);
  useEffect(() => applyTheme(theme), [theme]);
  const submitRef = useRef<HTMLButtonElement>(null);
  const demo = useDemoAccess();
  const access = demo.data;
  const demoHeading = useRef<HTMLHeadingElement>(null);

  // Just unlocked on this page: the invitation panel is gone, so continue at the demo accounts.
  const wasLocked = useRef(false);
  useEffect(() => {
    if (access && !access.unlocked) wasLocked.current = true;
    else if (access?.unlocked && wasLocked.current) {
      wasLocked.current = false;
      setAnnouncement("Demo access is unlocked on this device. Choose a demo account.");
      demoHeading.current?.focus();
    }
  }, [access]);

  // The demo account the form currently holds, if any; typing something else clears it.
  const selected = access?.unlocked && password === access.password ? username.trim() : "";

  function fillDemo(account: DemoAccount, demoPassword: string) {
    login.reset(); // the error of an earlier attempt no longer applies
    setUsername(account.username);
    setPassword(demoPassword);
    setAnnouncement(`Filled in ${account.username}, ${account.role_label}. Select Sign in.`);
    submitRef.current?.focus();
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    login.mutate({ username: username.trim(), password });
  }

  const error = login.isError ? login.error.message : null;

  return (
    <div className="signin-page">
      <header className="topbar">
        <div className="topbar-in">
          <div className="logo">
            <LogoMark className="logo-mark" />
            <div>
              <div className="logo-name">United Document Library</div>
              <div className="logo-sub">Document owner system</div>
            </div>
          </div>
          <div className="top-actions">
            <button type="button" className="top-btn" onClick={() => setTheme(nextTheme(theme))}>
              <Icon name="sun" size={16} />
              <span className="top-btn-word">Theme:</span> {THEME_LABEL[theme]}
            </button>
          </div>
        </div>
      </header>

      <main id="main" className="signin-stage">
        <div className="signin-stage-in">
          <section className="signin-card" aria-labelledby="signin-title">
            <div>
              <h1 id="signin-title">Sign in to United Document Library</h1>
              <p className="signin-lede">Use your United Document Library username and password.</p>
            </div>

            <form className="signin-form" onSubmit={submit} aria-describedby={error ? "signin-error" : undefined}>
              <div className="signin-field">
                <label htmlFor="username">Username</label>
                <div className="signin-control">
                  <Icon name="user" />
                  <input id="username" name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} required
                    value={username} onChange={(e) => setUsername(e.target.value)} />
                </div>
              </div>
              <div className="signin-field">
                <label htmlFor="password">Password</label>
                <div className="signin-control">
                  <Icon name="lock" />
                  <input id="password" name="password" type={showPassword ? "text" : "password"} autoComplete="current-password" required
                    value={password} onChange={(e) => setPassword(e.target.value)} />
                  <button type="button" className="signin-reveal" aria-pressed={showPassword}
                    aria-label="Show password" onClick={() => setShowPassword(!showPassword)}>
                    {showPassword ? (
                      <Icon>
                        <path d="M3 3l18 18" />
                        <path d="M10.6 5.1A10.7 10.7 0 0 1 12 5c6.4 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.1M6.6 6.6A17.4 17.4 0 0 0 2 12s3.6 7 10 7a9.9 9.9 0 0 0 5.4-1.6" />
                        <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />
                      </Icon>
                    ) : (
                      <Icon>
                        <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" />
                        <circle cx="12" cy="12" r="3" />
                      </Icon>
                    )}
                  </button>
                </div>
              </div>
              {error && (
                <p id="signin-error" className="form-error" role="alert">
                  {error}
                </p>
              )}
              <button ref={submitRef} type="submit" className="signin-submit" disabled={login.isPending}>
                {login.isPending ? "Signing in…" : "Sign in"}
              </button>
            </form>

            {access?.unlocked === false && access.invite && <InvitePanel />}
            {access?.unlocked && (
              <section className="signin-demo" aria-labelledby="signin-demo-title">
                <div className="signin-demo-head">
                  <Icon name="info" />
                  <h2 id="signin-demo-title" ref={demoHeading} tabIndex={-1}>
                    Demo accounts you can use
                  </h2>
                </div>
                <p className="signin-demo-help">
                  Choose an account to fill in the form, then select Sign in. Every demo account uses the password{" "}
                  <code>{access.password}</code>.
                </p>
                <ul className="signin-accounts">
                  {access.accounts.map((account) => (
                    <li key={account.username}>
                      <button type="button" className="signin-account" aria-pressed={selected === account.username}
                        onClick={() => fillDemo(account, access.password)}>
                        <span className="signin-avatar" aria-hidden="true">{initials(account.name)}</span>
                        <span className="signin-account-text">
                          <span className="signin-account-user">{account.username}</span>
                          <span className="sr-only">,</span>{" "}
                          <span className="signin-account-role">{account.role_label}</span>
                        </span>
                        <span className="signin-tick">
                          <Icon name="check" />
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {demo.isError && (
              <p className="signin-demo-help">Demo access could not be checked. Reload the page to try again.</p>
            )}
            <p className="sr-only" role="status">
              {announcement}
            </p>

            <p className="signin-help">Can't sign in? Contact your United Document Library administrator.</p>
          </section>

          <aside className="signin-welcome" aria-labelledby="signin-welcome-title">
            <span className="signin-tag">Synthetic sample data</span>
            <h2 id="signin-welcome-title">Pilot manuals, from the author's desk to the flight deck.</h2>
            <ul>
              <li>
                <span aria-hidden="true">
                  <Icon name="upload" size={18} />
                </span>
                Upload and check every revision before it is stored
              </li>
              <li>
                <span aria-hidden="true">
                  <Icon size={18}>
                    <rect x="3.5" y="4" width="7" height="16" rx="1.5" />
                    <rect x="13.5" y="4" width="7" height="16" rx="1.5" />
                    <path d="M6 9h2M16 9h2M16 13h2" />
                  </Icon>
                </span>
                See exactly what changed between any two revisions
              </li>
              <li>
                <span aria-hidden="true">
                  <Icon size={18}>
                    <circle cx="9" cy="8" r="3.5" />
                    <path d="M3 20a6 6 0 0 1 12 0" />
                    <path d="M15.5 11.5l2 2 4-4" />
                  </Icon>
                </span>
                A second person reviews and approves each one
              </li>
              <li>
                <span aria-hidden="true">
                  <Icon name="releases" size={18} />
                </span>
                Publish on an effective date and deliver to pilot apps
              </li>
            </ul>
          </aside>
        </div>
      </main>

      <footer className="signin-foot">
        <div className="signin-foot-in">United Document Library prototype. All content is synthetic and not for operational use.</div>
      </footer>
    </div>
  );
}
