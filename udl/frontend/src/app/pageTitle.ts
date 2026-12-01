/** Each screen names itself in the browser tab and in history (WCAG 2.4.2). The title in place
 * before is restored on the way out, so a screen without its own title shows "United Document Library". */
import { useEffect } from "react";

export function usePageTitle(title: string) {
  useEffect(() => {
    const before = document.title;
    document.title = `${title} · United Document Library`;
    return () => {
      document.title = before;
    };
  }, [title]);
}
