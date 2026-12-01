import { motion } from "framer-motion";

/** The menu groups; each has its own photo. */
export type Section = "work" | "content" | "release";

const BLOCKS: Record<Section, string[]> = {
  work: ["#051465", "#A4EBFF", "#1414D2"],
  content: ["#6A5EE6", "#B1AEF5", "#1414D2"],
  release: ["#002244", "#1414D2", "#A4EBFF"],
};
export const EASE = [0.22, 0.72, 0.2, 1] as const;

/** The band at the top of every page: the section's photo, ending in brand colour blocks.
 * Decorative only. The photos are set in styles.css (.hero-work and so on). */
export function Hero({ section }: { section: Section }) {
  return (
    <div className={`hero hero-${section}`} aria-hidden="true">
      <div className="hero-photo">
        <motion.div className="hero-image" initial={{ scale: 1.08 }} animate={{ scale: 1 }} transition={{ duration: 1.4, ease: EASE }} />
      </div>
      {BLOCKS[section].map((color, i) => (
        <motion.div key={i} className="hero-block" style={{ background: color }}
          initial={{ y: "100%" }} animate={{ y: 0 }} transition={{ duration: 0.6, ease: EASE, delay: 0.12 + i * 0.08 }} />
      ))}
    </div>
  );
}
