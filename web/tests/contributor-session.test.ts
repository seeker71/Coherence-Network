import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

import { POST as logout } from "@/app/session/logout/route";
import { POST as welcome } from "@/app/session/welcome/route";

const KEY = "coh_contributor_key";
const upstream = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

function ask(body: unknown, cookieKey?: string) {
  return welcome(
    new NextRequest("http://web.test/session/welcome", {
      method: "POST",
      headers: cookieKey ? { cookie: `${KEY}=${cookieKey}` } : {},
      body: typeof body === "string" ? body : JSON.stringify(body),
    }),
  );
}

/** An API where `keys` maps each valid key to its contributor. */
function api(keys: Record<string, string>) {
  upstream.mockImplementation(async (url, init) => {
    if (url.endsWith("/api/auth/whoami")) {
      const key = new Headers(init?.headers).get("authorization")?.replace("Bearer ", "") ?? "";
      return json(keys[key] ? { authenticated: true, contributor_id: keys[key] } : { authenticated: false });
    }
    const { name } = JSON.parse(String(init?.body));
    if (Object.values(keys).includes(name)) return json({ detail: "held" }, 409);
    return json({ api_key: `cc_${name}_new`, contributor_id: name }, 201);
  });
}

beforeEach(() => vi.stubGlobal("fetch", upstream));
afterEach(() => {
  vi.unstubAllGlobals();
  upstream.mockReset();
});

describe("starting a contributor session", () => {
  it("gets a first key for a free name and keeps it from page scripts", async () => {
    api({});
    const response = await ask({ name: "  alice " });
    expect(response.status).toBe(200);
    expect(response.cookies.get(KEY)).toMatchObject({ value: "cc_alice_new", httpOnly: true });
    expect(await response.text()).not.toContain("cc_alice_new");
  });

  it("renews the session a browser already has without a new key", async () => {
    api({ cc_mine: "alice" });
    const response = await ask({ name: "alice" }, "cc_mine");
    expect(response.cookies.get(KEY)?.value).toBe("cc_mine");
    expect(upstream).toHaveBeenCalledTimes(1);
  });

  it("asks for the key of a held name, and takes it only when it fits", async () => {
    api({ cc_mine: "alice", cc_bob: "bob" });
    const held = await ask({ name: "alice" }, "cc_bob");
    expect(held.status).toBe(409);
    expect((await held.json()).error).toBe("name_held");
    expect(held.cookies.get(KEY)).toBeUndefined();

    expect((await ask({ name: "alice", api_key: "cc_bob" })).status).toBe(401);
    const response = await ask({ name: "alice", api_key: "cc_mine" });
    expect(response.cookies.get(KEY)?.value).toBe("cc_mine");
  });

  it("answers plainly for a bad request and an unreachable API", async () => {
    expect((await ask("not json")).status).toBe(400);
    expect((await ask({ name: " " })).status).toBe(400);
    expect((await ask("null")).status).toBe(400);
    upstream.mockRejectedValue(new Error("refused"));
    expect((await ask({ name: "alice" })).status).toBe(502);
    upstream.mockResolvedValue(json({}, 500));
    expect((await ask({ name: "alice" })).status).toBe(502);
  });

  it("ends by clearing the key", async () => {
    expect((await logout()).cookies.get(KEY)).toMatchObject({ value: "", maxAge: 0 });
  });
});
