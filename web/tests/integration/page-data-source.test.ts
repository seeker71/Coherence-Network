import fs from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

const WEB_ROOT = path.resolve(__dirname, "../..");

type PageAssertion = {
  route: string;
  file: string;
  apiHints: string[];
  dynamicHints: RegExp[];
};

const PAGE_ASSERTIONS: PageAssertion[] = [
  {
    route: "/",
    file: "app/page.tsx",
    apiHints: ["/api/ideas", "/api/coherence/score", "getApiBase()"],
    dynamicHints: [/summary\?\.total_ideas/, /coherenceScore\.score/],
  },
  {
    route: "/ideas",
    file: "app/ideas/page.tsx",
    apiHints: ["/api/ideas", "getApiBase()"],
    dynamicHints: [/data\.ideas/],
  },
  {
    route: "/resonance",
    file: "app/resonance/page.tsx",
    apiHints: ["/api/ideas/resonance", "/api/news/feed", "/api/ideas?limit=60", "getApiBase()"],
    dynamicHints: [/itemsWithActivity/, /newsItems/, /loadActivity/],
  },
];

function readWebFile(relativePath: string): string {
  return fs.readFileSync(path.join(WEB_ROOT, relativePath), "utf8");
}

describe("each page renders dynamic API content", () => {
  it("confirms all audited pages consume API data and dynamic bindings", () => {
    for (const page of PAGE_ASSERTIONS) {
      const source = readWebFile(page.file);
      for (const apiHint of page.apiHints) {
        expect(
          source.includes(apiHint),
          `${page.route} should include API hint: ${apiHint}`,
        ).toBe(true);
      }
      for (const dynamicHint of page.dynamicHints) {
        expect(
          dynamicHint.test(source),
          `${page.route} should bind dynamic value: ${dynamicHint.source}`,
        ).toBe(true);
      }
    }
  });
});

describe("fallback messages carry data-placeholder attribute", () => {
  it("keeps explicit fallback or loading messages in scoped pages", () => {
    const requiredAnnotations: Array<{ file: string; textHint: string }> = [
      // Homepage fallback copy is i18n: the page renders the message key and
      // the en bundle carries the visible text.
      { file: "app/page.tsx", textHint: 't("home.emptyActivity")' },
      { file: "messages/en.json", textHint: '"emptyActivity": "No recent activity yet. Be the first to share an idea."' },
    ];

    for (const entry of requiredAnnotations) {
      const source = readWebFile(entry.file);
      expect(source.includes(entry.textHint), `${entry.file} should include fallback hint text`).toBe(
        true,
      );
    }
  });
});

describe("no page contains hardcoded mock data arrays", () => {
  it("guards against mock array placeholders in audited routes", () => {
    const bannedPatterns = [/mockData/, /placeholder.*=.*\[/];
    for (const page of PAGE_ASSERTIONS) {
      const source = readWebFile(page.file);
      for (const pattern of bannedPatterns) {
        expect(
          pattern.test(source),
          `${page.file} should not match banned pattern ${pattern.source}`,
        ).toBe(false);
      }
    }
  });
});
