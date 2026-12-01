/**
 * Install the service worker (sw/service-worker.js, built as /sw.js) so the
 * app opens with no network and can be added to the iPad's Home Screen.
 *
 * Only in a built release: the development server rebuilds files on every
 * change, and a worker serving old copies would get in the way.
 *
 * New releases reach pages that are already open: the app looks for a new
 * worker whenever it comes back to the foreground, and when a new release
 * takes over (the worker skips waiting and claims open pages) the page loads
 * it, but never while someone is typing. Reloading only reloads the app code;
 * saved manuals, notes, pending synchronization and the sign-in stay on the
 * device.
 */
export function registerServiceWorker(): void {
  if (!import.meta.env.PROD || typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;
  // The first install also "takes over" the page; only a replacement is a new release.
  const replacing = navigator.serviceWorker.controller !== null;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (replacing) reloadWhenIdle();
  });
  const register = () => {
    navigator.serviceWorker
      .register("/sw.js")
      .then((registration) => {
        document.addEventListener("visibilitychange", () => {
          if (document.visibilityState === "visible" && navigator.onLine) registration.update().catch(() => undefined);
        });
      })
      .catch((error: unknown) => {
        console.warn("The app could not be set up for offline use.", error);
      });
  };
  if (document.readyState === "complete") register();
  else window.addEventListener("load", register, { once: true });
}

function editing(doc: Document): boolean {
  const element = doc.activeElement as HTMLElement | null;
  return !!element && (element.tagName === "INPUT" || element.tagName === "TEXTAREA" || element.tagName === "SELECT" || element.isContentEditable);
}

/** Reload to the new release now, or as soon as the person stops typing. */
export function reloadWhenIdle(doc: Document = document, reload: () => void = () => window.location.reload()): void {
  if (!editing(doc)) {
    reload();
    return;
  }
  const retry = () => {
    setTimeout(() => {
      if (editing(doc)) return;
      doc.removeEventListener("focusout", retry);
      reload();
    }, 0);
  };
  doc.addEventListener("focusout", retry);
}
