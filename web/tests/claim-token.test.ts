import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

import { POST as proxied } from "@/app/api/[...path]/route";
import { POST as welcome } from "@/app/session/welcome/route";
import { signIn } from "@/lib/contributor-sign-in";
import { CONTRIBUTOR_KEY, claimTokenFor, clearLocalIdentity, ensureContributorId, keepContributor, NAME_KEY } from "@/lib/identity";

const upstream = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const sent = (call = 0) => JSON.parse(String(upstream.mock.calls[call][1]?.body));

beforeEach(() => {
  const kept = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    get length() {
      return kept.size;
    },
    key: (index: number) => [...kept.keys()][index] ?? null,
    getItem: (key: string) => kept.get(key) ?? null,
    setItem: (key: string, value: string) => void kept.set(key, String(value)),
    removeItem: (key: string) => void kept.delete(key),
  });
  vi.stubGlobal("fetch", upstream);
});
afterEach(() => {
  vi.unstubAllGlobals();
  upstream.mockReset();
});

describe("keeping who the API says a visitor is", () => {
  it.each([
    ["graduate and interest", { contributor_id: "maya-1", claim_token: "cl_a" }],
    ["a reaction", { reaction: { author_id: "maya-1" }, claim_token: "cl_a" }],
    ["a voice", { author_id: "maya-1", claim_token: "cl_a" }],
  ])("keeps the id and its token from %s", (_, answer) => {
    expect(keepContributor(answer)).toBe("maya-1");
    expect(localStorage.getItem(CONTRIBUTOR_KEY)).toBe("maya-1");
    expect(claimTokenFor("maya-1")).toBe("cl_a");
  });

  it("binds each token to its own id, also after the browser moves to another", () => {
    keepContributor({ reaction: { author_id: "maya-1" }, claim_token: "cl_a" });
    keepContributor({ contributor_id: "email-2", claim_token: "cl_b" });
    expect(localStorage.getItem(CONTRIBUTOR_KEY)).toBe("email-2");
    expect([claimTokenFor("maya-1"), claimTokenFor("email-2")]).toEqual(["cl_a", "cl_b"]);
    expect([claimTokenFor("maya"), claimTokenFor(""), claimTokenFor("constructor")]).toEqual(["", "", ""]);
  });

  it("keeps the token when a later answer has none, and the id when the words have no author", () => {
    keepContributor({ contributor_id: "maya-1", claim_token: "cl_a" });
    expect(keepContributor({ contributor_id: "maya-1", claim_token: null })).toBe("maya-1");
    expect(keepContributor({ author_id: null })).toBe("maya-1");
    expect(keepContributor({ author_id: "someone-else" })).toBe("maya-1");
    expect(claimTokenFor("maya-1")).toBe("cl_a");
  });

  it("keeps the token of a graduated visitor, and forgets it with the rest", async () => {
    localStorage.setItem(NAME_KEY, "Maya");
    upstream.mockResolvedValue(json({ contributor_id: "maya-1", claim_token: "cl_a" }));
    expect(await ensureContributorId("")).toBe("maya-1");
    expect(claimTokenFor("maya-1")).toBe("cl_a");
    clearLocalIdentity();
    expect(claimTokenFor("maya-1")).toBe("");
  });
});

describe("a first key for a contributor this browser made", () => {
  beforeEach(() => void keepContributor({ contributor_id: "maya-1", claim_token: "cl_a" }));

  it("sends the token in the body for that id, and lets go of it once a key stands", async () => {
    upstream.mockResolvedValue(json({ contributor_id: "maya-1" }));
    expect(await signIn("maya-1")).toEqual({ ok: true, contributorId: "maya-1" });
    expect(sent()).toMatchObject({ name: "maya-1", claim_token: "cl_a" });
    expect(upstream.mock.calls[0][0]).toBe("/session/welcome");
    expect(claimTokenFor("maya-1")).toBe("");
  });

  it("sends nothing for another name, and keeps the token then", async () => {
    upstream.mockResolvedValue(json({ contributor_id: "alice" }));
    await signIn("alice");
    expect(sent()).not.toHaveProperty("claim_token");
    expect(claimTokenFor("maya-1")).toBe("cl_a");
  });

  it("keeps the token after a refusal and when nobody answers", async () => {
    upstream.mockResolvedValueOnce(json({ error: "name_held" }, 409));
    expect(await signIn("maya-1")).toMatchObject({ ok: false, error: "name_held" });
    upstream.mockRejectedValueOnce(new Error("offline"));
    expect(await signIn("maya-1")).toMatchObject({ ok: false, error: "api_unavailable" });
    expect(claimTokenFor("maya-1")).toBe("cl_a");
  });
});

describe("the site's own routes", () => {
  const post = (path: string, body: unknown, headers: Record<string, string> = {}) =>
    new NextRequest(`http://web.test${path}`, {
      method: "POST",
      headers: { host: "web.test", "content-type": "application/json", ...headers },
      body: JSON.stringify(body),
    });

  it("/session/welcome hands the token to onboard and never back", async () => {
    upstream.mockImplementation(async () => json({ api_key: "cc_new", contributor_id: "maya-1" }, 201));
    const response = await welcome(post("/session/welcome", { name: "maya-1", claim_token: "cl_a" }));
    expect(upstream.mock.calls[0][0]).toMatch(/\/api\/onboard$/);
    expect(sent()).toEqual({ name: "maya-1", display_name: "maya-1", claim_token: "cl_a" });
    expect(await response.text()).not.toContain("cl_a");

    await welcome(post("/session/welcome", { name: "maya-1" }));
    expect(sent(1)).not.toHaveProperty("claim_token");
  });

  it.each(["concepts/lc-play/voices", "reactions/idea/one", "contributors/graduate", "interest/register"])(
    "the proxy sends the session's key along with %s",
    async (path) => {
      upstream.mockResolvedValue(json({}));
      const request = post(`/api/${path}`, { author_id: "maya-1" }, { cookie: "coh_contributor_key=cc_mine" });
      await proxied(request, { params: Promise.resolve({ path: path.split("/") }) });
      expect(new Headers(upstream.mock.calls[0][1]?.headers).get("x-api-key")).toBe("cc_mine");
    },
  );
});
