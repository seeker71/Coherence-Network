import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

const root = join(__dirname, "..");
const read = (file: string) => readFileSync(join(root, file), "utf8");

describe("Bali land design path", () => {
  it("is not a card on home or come-in", () => {
    // The land-design draft lives at its own /silence/built page.
    for (const page of ["app/page.tsx", "app/come-in/page.tsx"]) {
      expect(read(page)).not.toContain('href="/silence/built"');
    }
    expect(read("app/silence/built/page.tsx").length).toBeGreaterThan(0);
  });

  it("does not route the land path through Bumi Sehat as a community example", () => {
    for (const page of [
      "app/vision/aligned/[communityId]/page.tsx",
      "app/page.tsx",
      "app/come-in/page.tsx",
      "app/silence/built/page.tsx",
    ]) {
      expect(read(page)).not.toContain("Bumi Sehat");
    }
  });
});
