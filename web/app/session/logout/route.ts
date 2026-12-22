import { NextRequest, NextResponse } from "next/server";

import { endSession, fromThisSite } from "@/lib/contributor-session";

/** Sign out. Only a POST, because browsers and Next.js follow links ahead of a click. */
export async function POST(request: NextRequest): Promise<NextResponse> {
  if (!fromThisSite(request)) return NextResponse.json({ error: "bad_request" }, { status: 403 });
  return endSession(new NextResponse(null, { status: 303, headers: { Location: "/welcome" } }));
}
