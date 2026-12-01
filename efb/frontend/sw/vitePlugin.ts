import { createHash } from "node:crypto";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import type { Plugin } from "vite";

/** Every file under ``dir``, as URL paths. */
function publicFiles(dir: string, root = dir): string[] {
  let files: string[] = [];
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) files = files.concat(publicFiles(path, root));
    else files.push(`/${relative(root, path).split(sep).join("/")}`);
  }
  return files;
}

/**
 * Builds the service worker (sw/service-worker.js) into the release as
 * /sw.js, with the list of files to keep for offline start-up and a version
 * that changes whenever any of those files changes.
 */
export function serviceWorker(): Plugin {
  let publicDir = "";
  let root = "";
  return {
    name: "efb-service-worker",
    apply: "build",
    configResolved(config) {
      publicDir = config.publicDir;
      root = config.root;
    },
    generateBundle(_options, bundle) {
      const hash = createHash("sha256");
      const files = new Set<string>(["/", "/index.html"]);
      for (const [fileName, output] of Object.entries(bundle).sort(([a], [b]) => a.localeCompare(b))) {
        if (fileName.endsWith(".map")) continue;
        files.add(`/${fileName}`);
        hash.update(fileName);
        hash.update(output.type === "chunk" ? output.code : typeof output.source === "string" ? output.source : Buffer.from(output.source));
      }
      if (publicDir) {
        try {
          for (const file of publicFiles(publicDir)) {
            files.add(file);
            hash.update(file);
            hash.update(readFileSync(join(publicDir, file)));
          }
        } catch {
          // No public folder.
        }
      }
      const template = readFileSync(join(root, "sw", "service-worker.js"), "utf-8");
      hash.update(template);
      const source = template
        .replace("__EFB_VERSION__", hash.digest("hex").slice(0, 16))
        .replace("__EFB_PRECACHE__", JSON.stringify([...files].sort(), null, 2));
      this.emitFile({ type: "asset", fileName: "sw.js", source });
    },
  };
}
