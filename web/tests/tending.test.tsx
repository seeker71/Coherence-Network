import { createElement, type ComponentProps, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { MessagesProvider } from "@/components/MessagesProvider";
import { ChangeList } from "@/components/presence/NodeHistory";
import { PresenceRefineForm } from "@/components/presence/PresenceRefineForm";
import { RefineDoorway } from "@/components/presence/RefineDoorway";
import { TendingNote } from "@/components/presence/TendingNote";
import { bringBack, readHistory } from "@/lib/node-history";
import { BUNDLES } from "@/messages/manifest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: () => {} }) }));

const upstream = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();
afterEach(() => {
  vi.unstubAllGlobals();
  upstream.mockReset();
});

const html = (element: ReactElement, lang: "en" | "de" = "en") =>
  renderToStaticMarkup(
    createElement(MessagesProvider, { lang, messages: BUNDLES[lang], fallback: BUNDLES.en, children: element }),
  );

const revisions = [
  {
    revision_number: 2,
    captured_at: "2026-12-30T08:00:00Z",
    author: "contributor:maya-1",
    fields_changed: ["tagline", "presences"],
    snapshot: { name: "River", properties: { tagline: "It flows", presences: [] } },
  },
  { revision_number: 1, captured_at: null, author: null, fields_changed: ["name"], snapshot: { name: "Rivver" } },
];

describe("what changed on a node", () => {
  it("is read in order, with the state before each change", async () => {
    vi.stubGlobal("fetch", upstream);
    upstream.mockImplementation(async () => Response.json({ items: revisions }));
    const changes = await readHistory("place:a river");
    expect(upstream.mock.calls[0][0]).toContain("/api/graph/nodes/place%3Aa%20river/revisions");
    expect(changes).toEqual([
      {
        number: 2,
        when: "2026-12-30T08:00:00Z",
        who: "maya-1",
        canReturn: true,
        fields: [{ name: "tagline", before: "It flows" }, { name: "presences", before: "" }],
      },
      { number: 1, when: "", who: "", canReturn: true, fields: [{ name: "name", before: "Rivver" }] },
    ]);

    const list = html(createElement(ChangeList, { changes: changes!, onRestore: () => {} }), "de");
    expect(list.indexOf("maya-1")).toBeLessThan(list.indexOf("jemand"));
    expect(list).toContain("Rivver");
  });

  it("tells an unreadable history apart from an empty one", async () => {
    vi.stubGlobal("fetch", upstream);
    upstream.mockResolvedValueOnce(new Response(null, { status: 404 }));
    expect(await readHistory("x")).toBeNull();
    upstream.mockResolvedValueOnce(Response.json([]));
    expect(await readHistory("x")).toEqual([]);
    expect(html(createElement(ChangeList, { changes: [], onRestore: () => {} }))).toContain("Nothing has changed");
  });

  it("says when the state before a change is not known", async () => {
    vi.stubGlobal("fetch", upstream);
    upstream.mockResolvedValue(Response.json({ items: [{ ...revisions[1], snapshot: null }] }));
    expect(await readHistory("x")).toMatchObject([{ canReturn: false, fields: [{ name: "name", before: "" }] }]);
  });

  it("brings one state back", async () => {
    vi.stubGlobal("fetch", upstream);
    upstream.mockResolvedValue(Response.json({}));
    await bringBack("place:river", 2);
    expect(upstream.mock.calls[0][0]).toMatch(/\/api\/graph\/nodes\/place%3Ariver\/revisions\/2\/restore$/);
    expect(upstream.mock.calls[0][1]?.method).toBe("POST");
  });
});

describe("tending a page", () => {
  it("invites whoever has no name here yet to choose one", () => {
    const identity = { id: "place:river", name: "River" } as ComponentProps<typeof RefineDoorway>["identity"];
    const node = { id: "place:river", type: "place" };
    for (const page of [createElement(RefineDoorway, { identity }), createElement(PresenceRefineForm, { node })]) {
      expect(html(page)).toContain('href="/welcome"');
      expect(html(page)).toContain("Choose a name");
    }
  });

  it("says why a change was not kept", () => {
    const note = (status: number) => html(createElement(TendingNote, { answer: new Response(null, { status }) }));
    expect(note(200)).toBe("");
    expect(note(401)).toContain('href="/welcome"');
    expect(note(403)).toContain("own words");
    expect(note(500)).toContain("Try again");
  });

  it("has every word in every language", () => {
    const words = Object.keys(BUNDLES.en.tending as object);
    for (const bundle of Object.values(BUNDLES)) expect(Object.keys(bundle.tending as object)).toEqual(words);
  });
});
