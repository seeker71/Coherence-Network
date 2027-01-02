import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { DraftNote } from "@/app/vision/[conceptId]/_components/DraftNote";
import { createTranslator } from "@/lib/i18n";
import { LOCALES, type LocaleCode } from "@/lib/locales";
import { BUNDLES } from "@/messages/manifest";

const note = (author_type: string, translator_model: string | null, lang: LocaleCode = "de", invite = true) =>
  renderToStaticMarkup(
    createElement(DraftNote, {
      wording: { status: "canonical", author_type, translator_model },
      t: createTranslator(lang),
      onImage: false,
      invite,
    }),
  );

describe("the line that says a wording is a draft", () => {
  it("names who made it and leads to the voices", () => {
    expect(note("translation_machine", "claude-opus-5-6")).toContain("Entwurf, übersetzt von Claude.");
    expect(note("translation_machine", "hy-mt3-1.8b")).toContain("Entwurf, übersetzt von Hy-MT3.");
    expect(note("translation_machine", "hy-mt3-1.8b, reworded by claude-opus-5-6")).toContain("von Hy-MT3 &amp; Claude.");
    expect(note("translation_machine", null)).toContain("Entwurf, maschinell übersetzt.");
    expect(note("translation_machine", null)).toContain('href="#voices"');
  });

  it("gives no link where the page has no voices, and no line where a person worded it", () => {
    expect(note("translation_machine", null, "de", false)).not.toContain("href");
    expect(note("translation_human", null)).toBe("");
    expect(note("original_human", null)).toBe("");
  });

  it("is worded in every language of the site", () => {
    for (const { code } of LOCALES) {
      const vision = BUNDLES[code].vision as Record<string, string>;
      expect(vision.draftBy, code).toContain("{maker}");
      expect(vision.draftByMachine, code).toBeTruthy();
      expect(vision.draftInvite, code).toBeTruthy();
    }
  });
});
