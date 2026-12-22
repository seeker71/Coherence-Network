import { NextRequest, NextResponse } from "next/server";

import { loadPublicWebConfig } from "@/lib/app-config";
import { readSessionKey, startSession } from "@/lib/contributor-session";

const _config = loadPublicWebConfig();
const API_URL = _config.localApiBaseUrl || _config.apiBaseUrl || "http://api:8000";
const MAX_NAME_LENGTH = 80;

/**
 * Start a contributor session for a name.
 *
 * - `api_key` given: the session starts when that key belongs to the name.
 * - this browser already holds the name's key: the session is renewed.
 * - otherwise the API gives a first key, or answers 409 for a held name.
 */
export async function POST(request: NextRequest): Promise<NextResponse> {
  let payload: { name?: unknown; api_key?: unknown } | null;
  try {
    payload = await request.json();
  } catch {
    return problem("invalid_json", "The request was not JSON.", 400);
  }

  const name = text(payload?.name).slice(0, MAX_NAME_LENGTH);
  if (!name) return problem("name_required", "Please choose a name.", 400);

  const givenKey = text(payload?.api_key);
  try {
    const key = givenKey || readSessionKey(request);
    if (key && (await contributorOf(key)) === name) return started(name, key);
    if (givenKey) {
      return problem("key_rejected", `That key does not belong to ${name}, or was revoked.`, 401);
    }
    return await register(name);
  } catch {
    return problem("api_unavailable", "The network could not be reached. Try again in a moment.", 502);
  }
}

async function register(name: string): Promise<NextResponse> {
  const upstream = await fetch(`${API_URL}/api/onboard`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, display_name: name }),
    cache: "no-store",
  });
  if (upstream.status === 409) {
    return problem("name_held", `${name} already has a key. Enter that key, or choose a different name.`, 409);
  }
  if (upstream.status === 422) {
    return problem("name_refused", "That name cannot be used here. Try letters, numbers, spaces or hyphens.", 422);
  }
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

function problem(error: string, message: string, status: number): NextResponse {
  return NextResponse.json({ error, message }, { status });
}

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}
