import type { NextRequest, NextResponse } from "next/server";

/**
 * The browser's contributor session: two cookies, written on the server only.
 * The API key is httpOnly, so page scripts never see it; the /api proxy turns
 * it into the headers the API expects. The name is there for pages to show.
 */

const KEY_COOKIE = "coh_contributor_key";
export const NAME_COOKIE = "coh_contributor_name";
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

/**
 * Whether a request came from this site's own pages, so that another site
 * cannot change the session. The public host is read from the headers, because
 * behind the reverse proxy `nextUrl.origin` can be an internal address.
 */
export function fromThisSite(request: NextRequest): boolean {
  const origin = request.headers.get("origin");
  if (origin === null) return true;
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  return URL.canParse(origin) && new URL(origin).host === host;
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
