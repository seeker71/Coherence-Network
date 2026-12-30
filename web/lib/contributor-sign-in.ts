import { NAME_COOKIE } from "@/lib/contributor-session";
import { claimTokenFor, forgetClaimToken } from "@/lib/identity";

/** Why a sign-in was refused; `signIn.<reason>` in web/messages says it in words. */
export type Refusal =
  | "name_held"
  | "key_rejected"
  | "name_refused"
  | "signed_in"
  | "bad_request"
  | "api_unavailable";

export type SignInOptions = {
  /** A key the person holds for the name. */
  apiKey?: string;
  /** Let go of the key this browser holds for another name. */
  switching?: boolean;
};

export type SignIn =
  | { ok: true; contributorId: string }
  | { ok: false; error: Refusal; signedInAs?: string };

/**
 * Give this browser the key for a contributor name: a first key for a free
 * name, the one it already holds, or the one passed in. For a contributor this
 * browser made, the claim token goes along as proof until a key stands.
 * Safe to repeat.
 */
export async function signIn(name: string, { apiKey, switching }: SignInOptions = {}): Promise<SignIn> {
  try {
    const response = await fetch("/session/welcome", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, api_key: apiKey, claim_token: claimTokenFor(name) || undefined, switching }),
    });
    const answer = await response.json();
    if (!response.ok) return { ok: false, error: answer.error, signedInAs: answer.signed_in_as };
    forgetClaimToken(answer.contributor_id);
    return { ok: true, contributorId: answer.contributor_id };
  } catch {
    return { ok: false, error: "api_unavailable" };
  }
}

/** The contributor this browser is signed in as, or "". Browser only. */
export function signedInName(): string {
  const prefix = `${NAME_COOKIE}=`;
  const cookie = document.cookie.split("; ").find((pair) => pair.startsWith(prefix));
  return cookie ? decodeURIComponent(cookie.slice(prefix.length)) : "";
}
