import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ConnectedConcepts } from "@/app/vision/[conceptId]/_components/ConnectedConcepts";
import { withoutConnectedSection } from "@/lib/connected-section";
import { createTranslator } from "@/lib/i18n";
import { LOCALES } from "@/lib/locales";

const story = (heading: string, body = "→ lc-pulse, lc-sensing") =>
  `# Title\n\nProse.\n\n## Practice\n\n- one\n\n## ${heading}\n\n${body}\n`;

const below = (code: (typeof LOCALES)[number]["code"]) =>
  renderToStaticMarkup(
    createElement(ConnectedConcepts, {
      outgoing: [{ id: "e", from: "lc-a", to: "lc-pulse", type: "analogous-to" }],
      incoming: [],
      nameMap: {},
      mode: "full",
      t: createTranslator(code),
    }),
  );

describe("the list of connected concepts stands once on a concept page", () => {
  it("leaves the story's own list out under every heading the translations use", () => {
    for (const heading of [
      "Connected Frequencies",
      "Fréquences Connectées",
      "Fréquences connectées".normalize("NFD"),
      "Fréquences connexes",
      "Fréquences Reliées",
      "Frequências Conectadas",
      "Frecuencias conectadas",
    ]) {
      expect(withoutConnectedSection(story(heading)), heading).toBe("# Title\n\nProse.\n\n## Practice\n\n- one");
    }
  });

  it("heads the list below in the reader's words, which a story may use as well", () => {
    for (const { code } of LOCALES) {
      const heading = below(code).match(/<h2[^>]*>([^<]*)<\/h2>/)?.[1] ?? "";
      expect(heading, code).not.toContain("vision.");
      expect(withoutConnectedSection(story(heading)), code).not.toContain("→");
    }
  });

  it("keeps hand-written references, prose under such a heading, and what follows the list", () => {
    for (const kept of [
      story("Références croisées"),
      story("Cross-References"),
      story("Fréquences connectées", "Une phrase.\n\n→ lc-pulse"),
    ]) {
      expect(withoutConnectedSection(kept)).toBe(kept.trimEnd());
    }
    const followed = withoutConnectedSection(`${story("Fréquences connectées")}\n## Sources\n\n- a book\n`);
    expect(followed).toContain("## Practice\n\n- one\n\n## Sources\n\n- a book");
    expect(followed).not.toContain("→");
  });
});
