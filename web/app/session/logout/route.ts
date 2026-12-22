import { NextRequest, NextResponse } from "next/server";

import { endSession } from "@/lib/contributor-session";

export async function POST(): Promise<NextResponse> {
  return endSession(NextResponse.json({ ok: true }));
}

export async function GET(request: NextRequest): Promise<NextResponse> {
  return endSession(NextResponse.redirect(new URL("/", request.nextUrl.origin), 303));
}
