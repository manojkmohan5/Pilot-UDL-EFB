import { motion } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";

import { useLogout } from "./auth";
import { EASE, Hero, type Section } from "./Hero";
import { Icon, type IconName } from "./Icon";
import { LogoMark } from "./Logo";
import { applyTheme, nextTheme, readTheme, THEME_LABEL, type Theme } from "./theme";
import { ROLE_LABEL, type Role, type User } from "./types";
import { useUnread } from "../features/forms/queries";

/** Navigation. Each entry belongs to one workstream; the route prefixes are fixed here. An entry with
 * `roles` is shown only to those roles (its page refuses everyone else too). */
const NAV: { label: string; section: Section; items: { to: string; label: string; icon: IconName; roles?: Role[] }[] }[] = [
  {
    label: "Work",
    section: "work",
    items: [
      { to: "/", label: "Dashboard", icon: "dashboard" },
      { to: "/review", label: "Review queue", icon: "review" },
      { to: "/upload", label: "Upload", icon: "upload" },
      { to: "/forms", label: "Forms", icon: "note" },
    ],
  },
  {
    label: "Content",
    section: "content",
    items: [
      { to: "/library", label: "Library", icon: "library" },
      { to: "/organize", label: "Organize", icon: "organize" },
      { to: "/search", label: "Search", icon: "search" },
      { to: "/compare", label: "Compare revisions", icon: "compare" },
    ],
  },
  {
    label: "Release",
    section: "release",
    items: [
      { to: "/releases", label: "Releases", icon: "releases" },
      { to: "/distribution", label: "Distribution", icon: "distribution" },
      { to: "/pickup", label: "EFB pickup", icon: "inbox", roles: ["admin", "superadmin"] },
      { to: "/links", label: "Deep links", icon: "links" },
      { to: "/audit", label: "Audit trail", icon: "audit" },
    ],
  },
  {
    label: "Administration",
    section: "work",
    items: [{ to: "/accounts", label: "Accounts and access", icon: "user", roles: ["superadmin"] }],
  },
];

/** The menu as `role` sees it: the entries it may open, and only the groups that keep one. */
const menuFor = (role: Role) =>
  NAV.map((group) => ({ ...group, items: group.items.filter((item) => !item.roles || item.roles.includes(role)) })).filter((group) => group.items.length);

/** The menu group a page belongs to, for its photo band; the deep-link reader (/doc/...) is content. */
function sectionOf(page: string): Section {
  if (page === "doc") return "content";
  return NAV.find((group) => group.items.some((item) => item.to === `/${page}`))?.section ?? "work";
}

export function Shell({ user }: { user: User }) {
  const unread = useUnread().data?.unread ?? 0; // forms sent to this person and not opened yet
  const logout = useLogout();
  const [theme, setTheme] = useState<Theme>(readTheme);
  useEffect(() => applyTheme(theme), [theme]);
  // The first path segment names the page; moving between pages fades the new one in.
  const page = useLocation().pathname.split("/")[1] ?? "";
  const section = sectionOf(page);
  // The menu scrolls on its own (sideways on narrow screens, down in a short window): bring the
  // current page's link into it.
  const side = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const link = side.current?.querySelector<HTMLElement>('a[aria-current="page"]');
    if (!side.current || !link) return;
    const menu = side.current.getBoundingClientRect();
    const box = link.getBoundingClientRect();
    if (box.left < menu.left || box.right > menu.right) side.current.scrollLeft += box.left - menu.left - 16;
    if (box.top < menu.top || box.bottom > menu.bottom) side.current.scrollTop += box.top - menu.top - 16;
  }, [page]);

  return (
    <div className="app">
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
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
            <p className="who">
              <span className="who-name">{user.name}</span>
              <span className="who-role">{ROLE_LABEL[user.role]}</span>
            </p>
            <button type="button" className="top-btn" onClick={() => setTheme(nextTheme(theme))}>
              <Icon name="sun" size={16} />
              <span className="top-btn-word">Theme:</span> {THEME_LABEL[theme]}
            </button>
            <button type="button" className="top-btn" onClick={() => logout.mutate()} disabled={logout.isPending}>
              <Icon name="signOut" size={16} />
              Sign out
            </button>
          </div>
        </div>
      </header>
      <div className="frame">
        {/* The menu is sticky and scrolls on its own: measure the highlight against it, not the page,
            so a page change that moves the window scroll does not throw the highlight off. */}
        <motion.div className="side" ref={side} layout layoutRoot>
          <nav aria-label="Main">
            {menuFor(user.role).map((group) => (
              <div className="nav-group" key={group.label}>
                <p className="nav-label">{group.label}</p>
                <ul className="nav">
                  {group.items.map((item) => (
                    <li key={item.to}>
                      <NavLink to={item.to} end={item.to === "/"}>
                        {({ isActive }) => (
                          <>
                            {isActive && (
                              <motion.span layoutId="nav-active" className="nav-active" transition={{ type: "spring", stiffness: 420, damping: 38 }} />
                            )}
                            <Icon name={item.icon} />
                            <span className="nav-text">
                              {item.label}
                              {item.to === "/forms" && unread > 0 && (
                                <span className="nav-count">
                                  <span className="sr-only">, </span>
                                  {unread} new
                                </span>
                              )}
                            </span>
                            <Icon name="chevron" size={16} />
                          </>
                        )}
                      </NavLink>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </nav>
        </motion.div>
        <div className="main-col">
          <main id="main" className="content" tabIndex={-1}>
            <Hero key={section} section={section} />
            <motion.div key={page} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.32, ease: EASE }}>
              <Outlet context={user} />
            </motion.div>
          </main>
          <footer className="site-foot">
            <p className="foot-band">United Document Library · Document owner system</p>
            <div className="foot-black">
              <span className="wordmark">
                UNITED DOCUMENT LIBRARY <LogoMark className="wordmark-mark" />
              </span>
              <span>Prototype. All content is synthetic sample data and not for operational use.</span>
            </div>
          </footer>
        </div>
      </div>
    </div>
  );
}
