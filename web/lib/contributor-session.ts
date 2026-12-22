import type { NextRequest, NextResponse } from "next/server";

/**
 * The browser's contributor session: two cookies, written and read on the
 * server only. The API key is httpOnly, so page scripts never see it; the
 * /api proxy turns it into the headers the API expects.
 */

const KEY_COOKIE = "coh_contributor_key";
const NAME_COOKIE = "coh_contributor_name";
const ONE_YEAR_SECONDS = 60 * 60 * 24 * 365;

export function readSessionKey(request: NextRequest): string {
  return request.cookies.get(KEY_COOKIE)?.value ?? "";
}

export function startSession(response: NextResponse, contributorId: string, apiKey: string): NextResponse {
  return writeCookies(response, contributorId, apiKey, ONE_YEAR_SECONDS);
}

export function endSession(response: NextResponse): NextResponse {
  return writeCookies(response, "", "", 0);
}

function writeCookies(response: NextResponse, name: string, key: string, maxAge: number): NextResponse {
  const shared = {
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge,
  } as const;
  response.cookies.set({ name: KEY_COOKIE, value: key, httpOnly: true, ...shared });
  response.cookies.set({ name: NAME_COOKIE, value: name, httpOnly: false, ...shared });
  return response;
}
