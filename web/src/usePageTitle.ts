import { useEffect } from "react";

/** Sets the tab title for this page; a single-page app otherwise keeps one title for every route. */
export function usePageTitle(title: string): void {
  useEffect(() => {
    document.title = `${title} | Directive Copilot`;
  }, [title]);
}
