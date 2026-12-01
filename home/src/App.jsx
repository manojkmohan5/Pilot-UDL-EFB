/**
 * The front page: United Document Library on one side, Pilot EFB on the other, split by a slanted
 * seam. Pointing at a side, or tabbing to it, widens it and shows more about that application;
 * the other side steps back. Selecting a side opens its application.
 */
import { AnimatePresence, MotionConfig, motion, useReducedMotion, useSpring, useTransform } from "framer-motion";
import { useEffect, useState } from "react";

import udlLogo from "../../udl/frontend/src/assets/udl-logo-180.png";
import udlPicture from "../../udl/frontend/src/assets/hero-release.jpg";
import efbLogo from "../../efb/frontend/public/icons/icon-192.png";
import efbPicture from "../../efb/frontend/src/assets/sign-in-cockpit-dark.jpg";

// Each application runs on its own port of this computer: ?udl=5174&efb=5173 when they are not the usual ones.
const params = new URLSearchParams(window.location.search);
const address = (port) => `${window.location.protocol}//${window.location.hostname}:${port}/`;

const APPS = {
  udl: {
    name: "United Document Library",
    audience: "For the document team",
    tagline: "Author, review and publish every manual revision, then deliver it to the flight deck.",
    points: [
      "Upload XML and PDF: every file is checked before anything is stored",
      "See exactly what changed; a second person reviews and approves",
      "Publish on an effective date; each revision comes into force by itself",
      "Send Pilot EFB its key and its packages, with proof of delivery",
    ],
    action: "Open United Document Library",
    logo: udlLogo,
    picture: udlPicture,
    url: address(params.get("udl") || "5174"),
  },
  efb: {
    name: "Pilot EFB",
    audience: "For pilots",
    tagline: "The manuals for each pilot's fleet, ready on the iPad, online or offline.",
    points: [
      "Current and upcoming revisions, delivered from United Document Library",
      "Notes and highlights that follow the content from revision to revision",
      "Search, deep links, checklists and forms",
      "Reading and search without a network",
    ],
    action: "Open Pilot EFB",
    logo: efbLogo,
    picture: efbPicture,
    url: address(params.get("efb") || "5173"),
  },
};

const SLANT = 6; // half the seam's lean, in percent of the width
const SEAM = { udl: 62, efb: 38, none: 50 }; // where the seam sits, by the side in focus
const settle = { type: "spring", stiffness: 160, damping: 26, mass: 0.9 };
const list = { hidden: {}, shown: { transition: { staggerChildren: 0.06, delayChildren: 0.08 } } };
const point = {
  hidden: { opacity: 0, y: 14 },
  shown: { opacity: 1, y: 0, transition: settle },
};

/** Whether the application answers at `url`: null while checking. Asks every 5 seconds. */
function useRunning(url) {
  const [running, setRunning] = useState(null);
  useEffect(() => {
    let alive = true;
    const check = () =>
      fetch(url, { mode: "no-cors", cache: "no-store" }).then(
        () => alive && setRunning(true),
        () => alive && setRunning(false),
      );
    check();
    const timer = setInterval(check, 5000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [url]);
  return running;
}

/** True on narrow screens, where the two sides are stacked instead of split. */
function useStacked() {
  const query = "(max-width: 860px)";
  const [stacked, setStacked] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const media = window.matchMedia(query);
    const update = () => setStacked(media.matches);
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return stacked;
}

function Side({ id, side, focus, onFocusSide, stacked, clip }) {
  const app = APPS[id];
  const running = useRunning(app.url);
  const inFocus = stacked || focus === id;
  const behind = !stacked && focus !== null && focus !== id;
  const look = inFocus
    ? { scale: 1.07, filter: "grayscale(0) brightness(0.9) saturate(1.1)" }
    : behind
      ? { scale: 1, filter: "grayscale(0.7) brightness(0.42) saturate(0.8)" }
      : { scale: 1.02, filter: "grayscale(0.15) brightness(0.7) saturate(1)" };

  return (
    <motion.section
      className={`side side--${side}`}
      aria-labelledby={`${id}-title`}
      style={stacked ? undefined : { clipPath: clip }}
      onMouseEnter={() => onFocusSide(id)}
      onFocus={() => onFocusSide(id)}
      onBlur={(event) => !event.currentTarget.contains(event.relatedTarget) && onFocusSide(null)}
      onClick={(event) => !event.target.closest("a") && window.location.assign(app.url)}
    >
      <motion.img
        className="side__picture"
        src={app.picture}
        alt=""
        initial={false}
        animate={look}
        transition={{ duration: 1.1, ease: [0.22, 1, 0.36, 1] }}
      />
      <div className="side__shade" />
      <motion.div
        className="side__content"
        initial={{ opacity: 0, x: side === "left" ? -56 : 56 }}
        animate={{
          opacity: behind ? 0.78 : 1,
          x: 0,
          scale: behind ? 0.84 : 1,
          width: stacked ? "100%" : inFocus ? "40vw" : "34vw",
        }}
        transition={settle}
      >
        <p className="side__audience">
          <img className="side__logo" src={app.logo} alt="" />
          {app.audience}
        </p>
        <h2 id={`${id}-title`} className="side__title">
          {app.name}
        </h2>
        <p className="side__tagline">{app.tagline}</p>
        <AnimatePresence initial={false}>
          {inFocus && (
            <motion.ul
              key="points"
              className="side__points"
              variants={list}
              initial="hidden"
              animate="shown"
              exit={{ opacity: 0, transition: { duration: 0.15 } }}
            >
              {app.points.map((text) => (
                <motion.li key={text} variants={point}>
                  {text}
                </motion.li>
              ))}
            </motion.ul>
          )}
        </AnimatePresence>
        <div className="side__actions">
          <motion.a className="side__open" href={app.url} whileHover={{ x: 4 }} whileTap={{ scale: 0.97 }} transition={settle}>
            {app.action}
            <span aria-hidden="true">&nbsp;→</span>
          </motion.a>
          <span className="side__status" data-running={running === null ? "unknown" : String(running)}>
            {running === null ? "Checking…" : running ? "Running" : "Not running"}
          </span>
        </div>
      </motion.div>
    </motion.section>
  );
}

export function App() {
  const [focus, setFocus] = useState(null);
  const stacked = useStacked();
  const reduce = useReducedMotion();
  const seam = useSpring(SEAM.none, { stiffness: 120, damping: 22 });
  useEffect(() => {
    const target = SEAM[focus ?? "none"];
    if (reduce) seam.jump(target);
    else seam.set(target);
  }, [focus, reduce, seam]);
  const clip = useTransform(seam, (s) => `polygon(${s + SLANT}% 0, 100% 0, 100% 100%, ${s - SLANT}% 100%)`);
  const seamTop = useTransform(seam, (s) => s + SLANT);
  const seamBottom = useTransform(seam, (s) => s - SLANT);

  return (
    <MotionConfig reducedMotion="user">
      <div className={stacked ? "stage stage--stacked" : "stage"} onMouseLeave={() => setFocus(null)}>
        <motion.header className="bar" initial={{ opacity: 0, y: -12 }} animate={{ opacity: 1, y: 0 }} transition={{ ...settle, delay: 0.3 }}>
          <p className="bar__brands">
            <img src={udlLogo} alt="" />
            <span>United Document Library</span>
            <span className="bar__and" aria-hidden="true">+</span>
            <img src={efbLogo} alt="" />
            <span>Pilot EFB</span>
          </p>
          <p className="bar__hint">Point at a side to see more. Select it to open.</p>
        </motion.header>
        <main className="sides">
          <h1 className="visually-hidden">Choose United Document Library or Pilot EFB</h1>
          <Side id="udl" side="left" focus={focus} onFocusSide={setFocus} stacked={stacked} />
          <Side id="efb" side="right" focus={focus} onFocusSide={setFocus} stacked={stacked} clip={clip} />
          {!stacked && (
            <svg className="seam" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              <defs>
                <linearGradient id="seam-light" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" stopColor="#F4B321" stopOpacity="0" />
                  <stop offset="0.5" stopColor="#F4B321" stopOpacity="0.95" />
                  <stop offset="1" stopColor="#F4B321" stopOpacity="0" />
                </linearGradient>
              </defs>
              <motion.line
                x1={seamTop}
                y1="0"
                x2={seamBottom}
                y2="100"
                stroke="url(#seam-light)"
                strokeWidth="2"
                vectorEffect="non-scaling-stroke"
                initial={{ pathLength: 0, opacity: 0 }}
                animate={{ pathLength: 1, opacity: 1 }}
                transition={{ duration: 1.2, ease: [0.22, 1, 0.36, 1], delay: 0.2 }}
              />
            </svg>
          )}
        </main>
        <motion.footer className="flow" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.6, duration: 0.6 }}>
          <h2 className="visually-hidden">How the two applications work together</h2>
          <ol>
            <li>UDL publishes, and sends Pilot EFB its key</li>
            <li>Pilot EFB collects it and installs the packages</li>
            <li>Pilots read; UDL sees each delivery</li>
          </ol>
          <p>Synthetic sample data, not for operational use</p>
        </motion.footer>
      </div>
    </MotionConfig>
  );
}
