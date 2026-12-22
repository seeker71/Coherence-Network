import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

import * as logoutRoute from "@/app/session/logout/route";
import { POST as welcome } from "@/app/session/welcome/route";

const KEY = "coh_contributor_key";
const upstream = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

/** A request as it arrives behind the proxy: an internal address, the public host in a header. */
function post(path: string, headers: Record<string, string>, body?: string) {
  return new NextRequest(`http://web-internal:3000${path}`, {
    method: "POST",
    headers: { host: "web.test", ...headers },
    body,
  });
}

function ask(body: unknown, cookieKey?: string, headers: Record<string, string> = {}) {
  return welcome(
    post(
      "/session/welcome",
      { "content-type": "application/json", ...(cookieKey && { cookie: `${KEY}=${cookieKey}` }), ...headers },
      typeof body === "string" ? body : JSON.stringify(body),
    ),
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
    const held = await ask({ name: "alice" });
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

  it("keeps the key of another name until the request says to switch", async () => {
    api({ cc_bob: "bob" });
    const refused = await ask({ name: "alice" }, "cc_bob");
    expect(refused.status).toBe(409);
    expect(await refused.json()).toEqual({ error: "signed_in", signed_in_as: "bob" });
    expect(refused.cookies.get(KEY)).toBeUndefined();
    expect(upstream).toHaveBeenCalledTimes(1); // no key was made for alice either

    const switched = await ask({ name: "alice", switching: true }, "cc_bob");
    expect(switched.cookies.get(KEY)?.value).toBe("cc_alice_new");
  });

  it("needs no switch when the key it holds is no longer valid", async () => {
    api({});
    expect((await ask({ name: "alice" }, "cc_revoked")).status).toBe(200);
  });

  it("refuses other sites and anything a plain form can send", async () => {
    api({});
    const status = async (headers: Record<string, string>) => (await ask({ name: "alice" }, "", headers)).status;
    expect(await status({ origin: "https://web.test" })).toBe(200);
    expect(await status({ origin: "https://www.test", "x-forwarded-host": "www.test" })).toBe(200);
    expect(await status({ origin: "https://elsewhere.test" })).toBe(403);
    expect(await status({ origin: "http://web-internal:3000" })).toBe(403);
    expect(await status({ origin: "null" })).toBe(403);
    expect(await status({ "content-type": "text/plain" })).toBe(415);
  });
});

describe("ending a contributor session", () => {
  it("clears the key and goes back to /welcome", async () => {
    const response = await logoutRoute.POST(post("/session/logout", { origin: "https://web.test" }));
    expect(response.cookies.get(KEY)).toMatchObject({ value: "", maxAge: 0 });
    expect(response.status).toBe(303);
    expect(response.headers.get("location")).toBe("/welcome");
  });

  it("happens only by a POST from this site, never by following a link", async () => {
    expect(logoutRoute).not.toHaveProperty("GET");
    const response = await logoutRoute.POST(post("/session/logout", { origin: "https://elsewhere.test" }));
    expect(response.status).toBe(403);
    expect(response.cookies.get(KEY)).toBeUndefined();
  });
});
