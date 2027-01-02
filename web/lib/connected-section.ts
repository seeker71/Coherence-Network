import type { LocaleCode } from "@/messages/manifest";

/**
 * How a story heads its list of connected concepts, language by language.
 *
 * A story is translated whole, so the heading arrives in the translator's
 * words ("Fréquences Connectées", "Fréquences reliées"). A new locale gets
 * its row here; the type asks for it.
 */
const CONNECTED_HEADINGS: Record<LocaleCode, RegExp> = {
  en: /^connected\s+frequencies$/i,
  de: /^verbundene\s+frequenzen$/i,
  es: /^frecuencias\s+(conectadas|relacionadas)$/i,
  fr: /^fréquences\s+(connectées|connexes|reliées)$/i,
  id: /^frekuensi\s+(yang\s+)?terhubung$/i,
  "pt-br": /^frequências\s+(conectadas|relacionadas)$/i,
};

/**
 * Take out the story's own list of connected concepts.
 *
 * The page shows that list from the graph below the story, so the one in the
 * text would stand there twice. Any language's heading is taken, whatever
 * language the page is read in, because some translations keep the English one.
 * Only a section that holds nothing but "→ lc-…" links goes: prose under such
 * a heading stays, and so do the hand-written cross-references.
 */
export function withoutConnectedSection(story: string): string {
  return story
    .split(/^(?=##[ \t])/m)
    .filter((section) => {
      const [first, ...body] = section.split("\n");
      const heading = first.replace(/^##[ \t]+/, "").trim().normalize("NFC");
      const named = first.startsWith("##") && Object.values(CONNECTED_HEADINGS).some((h) => h.test(heading));
      const links = body.map((line) => line.trim()).filter(Boolean);
      return !(named && links.every((line) => line.startsWith("→")));
    })
    .join("")
    .trimEnd();
}
