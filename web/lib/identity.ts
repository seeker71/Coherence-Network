/**
 * Soft-identity helpers shared across client surfaces.
 *
 * The Coherence Network uses these localStorage keys to hold a
 * visitor's presence:
 *
 *   · cc-reaction-author-name   — her human display name
 *   · cc-contributor-id         — the slug-id of her contributor
 *                                 graph node (once graduated)
 *   · cc-presence-fingerprint   — a short opaque per-device
 *                                 token so two visitors sharing a
 *                                 display name land on distinct
 *                                 contributor nodes
 *   · cc-invited-by             — the contributor_id of whoever
 *                                 invited her, if any — the root
 *                                 of her invite chain
 *   · cc-claim-tokens           — by contributor id, the proof the API
 *                                 gave once to whoever made that id;
 *                                 a first key for the id asks for it
 *
 * Every write into these keys runs through this module so the
 * surfaces stay consistent.
 */

export const NAME_KEY = "cc-reaction-author-name";
export const CONTRIBUTOR_KEY = "cc-contributor-id";
export const FINGERPRINT_KEY = "cc-presence-fingerprint";
export const INVITED_BY_KEY = "cc-invited-by";
export const EMAIL_KEY = "cc-email";
export const CLAIM_TOKENS_KEY = "cc-claim-tokens";

function readClaimTokens(): Record<string, string> {
  try {
    const kept = JSON.parse(localStorage.getItem(CLAIM_TOKENS_KEY) || "{}");
    return kept && typeof kept === "object" && !Array.isArray(kept) ? kept : {};
  } catch {
    return {};
  }
}

/**
 * The proof this browser holds for exactly this contributor id. It goes beside
 * the id in the body of every request made in that contributor's name, or in
 * the header X-Claim-Token when there is no body; never in a URL. Once a key
 * stands there is no token: the site's proxy adds the key instead.
 */
export function claimTokenFor(contributorId: string | null | undefined): string | undefined {
  const kept = readClaimTokens();
  return contributorId && Object.hasOwn(kept, contributorId) ? kept[contributorId] : undefined;
}

/** Let go of a proof that has been used: a key stands for the id now. */
export function forgetClaimToken(contributorId: string): void {
  const kept = readClaimTokens();
  if (!Object.hasOwn(kept, contributorId)) return;
  delete kept[contributorId];
  try {
    if (Object.keys(kept).length) localStorage.setItem(CLAIM_TOKENS_KEY, JSON.stringify(kept));
    else localStorage.removeItem(CLAIM_TOKENS_KEY);
  } catch {
    /* ignore */
  }
}

/** What the API answers when a visitor becomes, or acts as, a contributor. */
export type ContributorAnswer = {
  /** graduate, interest and a sign-in: who this visitor is. */
  contributor_id?: string | null;
  /** a voice: who it is kept under. */
  author_id?: string | null;
  /** a reaction: who it is kept under. */
  reaction?: { author_id?: string | null } | null;
  claim_token?: string | null;
};

/**
 * Keep the contributor id of an API answer, and the claim token that comes
 * with it only once, under that id. The author of a voice or reaction fills
 * an empty place and never replaces an id this browser already has. Returns
 * the id held afterwards, or "".
 */
export function keepContributor(answer: ContributorAnswer | null | undefined): string {
  const told = answer?.contributor_id || "";
  const id = told || answer?.reaction?.author_id || answer?.author_id || "";
  try {
    if (id && answer?.claim_token) {
      localStorage.setItem(CLAIM_TOKENS_KEY, JSON.stringify({ ...readClaimTokens(), [id]: answer.claim_token }));
    }
    const held = localStorage.getItem(CONTRIBUTOR_KEY) || "";
    if (!id || (held && !told)) return held;
    localStorage.setItem(CONTRIBUTOR_KEY, id);
  } catch {
    /* localStorage unavailable */
  }
  return id;
}

/** This browser holds the key of this contributor now: it acts as them, and needs no other proof. */
export function keepSignedIn(contributorId: string): void {
  keepContributor({ contributor_id: contributorId });
  forgetClaimToken(contributorId);
  try {
    if (!localStorage.getItem(NAME_KEY)) localStorage.setItem(NAME_KEY, contributorId);
    // Lets mounted components, such as the MeButton, read who this is again.
    window.dispatchEvent(new StorageEvent("storage", { key: CONTRIBUTOR_KEY }));
  } catch {
    /* ignore */
  }
}

export function ensureFingerprint(): string {
  try {
    const existing = localStorage.getItem(FINGERPRINT_KEY);
    if (existing) return existing;
    const fresh = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    localStorage.setItem(FINGERPRINT_KEY, fresh);
    return fresh;
  } catch {
    return `anon-${Math.random().toString(36).slice(2, 10)}`;
  }
}

export function readIdentity(): {
  name: string;
  contributorId: string;
  fingerprint: string;
  invitedBy: string;
  email: string;
} {
  let name = "";
  let contributorId = "";
  let invitedBy = "";
  let email = "";
  try {
    name = localStorage.getItem(NAME_KEY) || "";
    contributorId = localStorage.getItem(CONTRIBUTOR_KEY) || "";
    invitedBy = localStorage.getItem(INVITED_BY_KEY) || "";
    email = localStorage.getItem(EMAIL_KEY) || "";
    // Bridge to the legacy crypto-flow namespace: if cc-contributor-id
    // is empty but the crypto /join flow wrote coherence_contributor_id,
    // adopt it so MeButton + MePage recognize the visitor. One-way
    // copy — we prefer the cc-* namespace going forward.
    if (!contributorId) {
      const legacy = localStorage.getItem("coherence_contributor_id") || "";
      if (legacy) {
        contributorId = legacy;
        try {
          localStorage.setItem(CONTRIBUTOR_KEY, legacy);
        } catch {
          /* ignore */
        }
      }
    }
  } catch {
    /* ignore */
  }
  const fingerprint = ensureFingerprint();
  return { name, contributorId, fingerprint, invitedBy, email };
}

/**
 * Ensure the caller has a real contributor_id. When they already
 * have one, returns it unchanged. When they don't, calls the
 * graduate endpoint with their known identity claims and persists
 * the returned id. Idempotent — safe to call repeatedly.
 *
 * Multi-provider: when an email is available in localStorage the
 * graduate call is email-keyed, so the same visitor on their phone
 * and laptop resolves to one contributor. When only a name +
 * fingerprint is available (quick reactions before a sign-in), the
 * call falls back to the legacy per-device soft path.
 */
export async function ensureContributorId(
  apiBase: string,
): Promise<string | null> {
  const { name, contributorId, fingerprint, invitedBy, email } = readIdentity();
  if (contributorId) return contributorId;
  if (!name.trim()) return null;
  try {
    const body: Record<string, string> = {
      author_name: name.trim(),
      device_fingerprint: fingerprint,
    };
    if (email.trim()) body.email = email.trim();
    if (invitedBy.trim()) body.invited_by = invitedBy.trim();
    const res = await fetch(`${apiBase}/api/contributors/graduate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) return null;
    const data = await res.json();
    const id = keepContributor(data);
    if (id) {
      try {
        if (data.email) localStorage.setItem(EMAIL_KEY, data.email);
      } catch {
        /* ignore */
      }
      return id;
    }
  } catch {
    /* transient */
  }
  return null;
}

/**
 * Forget everything about this visitor on this device. Backend
 * state is untouched — the contributor node, edges, voices, and
 * reactions stay where they are in the graph, so signing back in
 * with the kept key, on another device or this one, restores
 * the full presence.
 */
export function clearLocalIdentity(): void {
  try {
    localStorage.removeItem(NAME_KEY);
    localStorage.removeItem(CONTRIBUTOR_KEY);
    localStorage.removeItem(FINGERPRINT_KEY);
    localStorage.removeItem(INVITED_BY_KEY);
    localStorage.removeItem(EMAIL_KEY);
    // Belt + suspenders — any cc-* accretion (chat drafts, dismissed
    // nudges, presence caches) washes out too.
    const toRemove: string[] = [];
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k && k.startsWith("cc-")) toRemove.push(k);
    }
    toRemove.forEach((k) => localStorage.removeItem(k));
    // Also clear the legacy crypto-flow namespace so a stale
    // coherence_contributor_id doesn't leak back in on next read.
    localStorage.removeItem("coherence_contributor_id");
    localStorage.removeItem("coherence_public_key");
    localStorage.removeItem("coherence_fingerprint");
  } catch {
    /* ignore */
  }
}
