import type { Citation } from "./api/client";

export type SectionGroup = { section: string | null; quotes: string[] };
export type DirectiveGroup = {
  directive: string;
  edition: string | null; // first non-null
  url: string | null; // first https source_url
  sections: SectionGroup[];
};

/** Groups quotes by directive then section, in order of first appearance. */
export function groupCitations(citations: Citation[]): {
  directives: DirectiveGroup[];
  unsourced: string[]; // quotes with directive === null
} {
  const directives: DirectiveGroup[] = [];
  const unsourced: string[] = [];
  for (const c of citations) {
    if (c.directive === null) {
      unsourced.push(c.quote);
      continue;
    }
    let group = directives.find((d) => d.directive === c.directive);
    if (!group) {
      group = {
        directive: c.directive,
        edition: null,
        url: null,
        sections: [],
      };
      directives.push(group);
    }
    group.edition ??= c.edition;
    if (c.source_url?.startsWith("https://")) group.url ??= c.source_url;
    let section = group.sections.find((s) => s.section === c.section);
    if (!section) {
      section = { section: c.section, quotes: [] };
      group.sections.push(section);
    }
    section.quotes.push(c.quote);
  }
  return { directives, unsourced };
}
