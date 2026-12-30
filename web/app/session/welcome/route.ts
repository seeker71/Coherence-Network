import { NextRequest, NextResponse } from "next/server";

import { loadPublicWebConfig } from "@/lib/app-config";
import { fromThisSite, readSessionKey, startSession } from "@/lib/contributor-session";
import type { Refusal } from "@/lib/contributor-sign-in";

const _config = loadPublicWebConfig();
const API_URL = _config.localApiBaseUrl || _config.apiBaseUrl || "http://api:8000";

/**
 * Start a contributor session for a name.
 *
 * - this browser already holds the name's key: the session is renewed.
 * - it holds the key of another name: refused unless the request says
 *   `switching`, because that key may be the only copy.
 * - `api_key` given: the session starts when that key belongs to the name.
 * - otherwise the API gives a first key, or answers 409 for a held name. A
 *   name whose contributor has no key yet is given to who sends its
 *   `claim_token`.
 */
export async function POST(request: NextRequest): Promise<NextResponse> {
  if (!fromThisSite(request)) return refused("bad_request", 403);
  if (!isJson(request)) return refused("bad_request", 415);
  const payload = await request.json().catch(() => null);

  const name = text(payload?.name);
  if (!name) return refused("bad_request", 400);

  const givenKey = text(payload?.api_key);
  const sessionKey = readSessionKey(request);
  try {
    const signedInAs = sessionKey ? await contributorOf(sessionKey) : null;
    if (signedInAs === name) return started(name, sessionKey);
    if (signedInAs && payload.switching !== true) return refused("signed_in", 409, signedInAs);
    if (!givenKey) return await register(name, text(payload.claim_token));
    return (await contributorOf(givenKey)) === name ? started(name, givenKey) : refused("key_rejected", 401);
  } catch {
    return refused("api_unavailable", 502);
  }
}

async function register(name: string, claimToken: string): Promise<NextResponse> {
  const upstream = await fetch(`${API_URL}/api/onboard`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, display_name: name, claim_token: claimToken || undefined }),
    cache: "no-store",
  });
  if (upstream.status === 409) return refused("name_held", 409);
  if (upstream.status === 422) return refused("name_refused", 422);
  if (!upstream.ok) throw new Error(`onboard answered ${upstream.status}`);
  const minted = (await upstream.json()) as { api_key: string; contributor_id: string };
  return started(minted.contributor_id, minted.api_key);
}

/** The contributor a key verifies as, or null. */
async function contributorOf(key: string): Promise<string | null> {
  const upstream = await fetch(`${API_URL}/api/auth/whoami`, {
    headers: { Authorization: `Bearer ${key}` },
    cache: "no-store",
  });
  if (!upstream.ok) throw new Error(`whoami answered ${upstream.status}`);
  const who = (await upstream.json()) as { authenticated?: boolean; contributor_id?: string };
  return who.authenticated ? (who.contributor_id ?? null) : null;
}

function started(contributorId: string, key: string): NextResponse {
  return startSession(NextResponse.json({ contributor_id: contributorId, name: contributorId }), contributorId, key);
}

function refused(error: Refusal, status: number, signedInAs?: string): NextResponse {
  return NextResponse.json({ error, signed_in_as: signedInAs }, { status });
}

/** Another site can post a form here, but cannot post JSON without permission. */
function isJson(request: NextRequest): boolean {
  return request.headers.get("content-type")?.split(";")[0].trim().toLowerCase() === "application/json";
}

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}
