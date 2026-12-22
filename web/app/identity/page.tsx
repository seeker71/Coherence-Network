"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { getApiBase } from "@/lib/api";
import { signIn } from "@/lib/contributor-sign-in";
import { readIdentity, NAME_KEY } from "@/lib/identity";

const API = getApiBase();
// Changes go through this site's own /api proxy, which adds the contributor's
// key from its httpOnly cookie.
const API_AS_CONTRIBUTOR = "";

type Identity = {
  id: string;
  contributor_id: string;
  provider: string;
  provider_id: string;
  display_name: string | null;
  avatar_url: string | null;
  verified: boolean;
  linked_at: string | null;
  metadata_json: string;
};

type ProviderInfo = {
  key: string;
  label: string;
  placeholder: string;
  category: string;
  canOAuth?: boolean;
  canVerify?: boolean;
};

const STATIC_PROVIDERS: Record<string, ProviderInfo[]> = {
  Social: [
    { key: "github", label: "GitHub", placeholder: "username", category: "Social", canOAuth: true },
    { key: "x", label: "X (Twitter)", placeholder: "@handle", category: "Social" },
    { key: "discord", label: "Discord", placeholder: "username#0000 or user ID", category: "Social" },
    { key: "telegram", label: "Telegram", placeholder: "@username", category: "Social" },
    { key: "mastodon", label: "Mastodon", placeholder: "user@instance.social", category: "Social" },
    { key: "bluesky", label: "Bluesky", placeholder: "handle.bsky.social", category: "Social" },
    { key: "linkedin", label: "LinkedIn", placeholder: "profile slug or URL", category: "Social" },
    { key: "reddit", label: "Reddit", placeholder: "u/username", category: "Social" },
    { key: "youtube", label: "YouTube", placeholder: "channel ID or @handle", category: "Social" },
    { key: "twitch", label: "Twitch", placeholder: "username", category: "Social" },
    { key: "instagram", label: "Instagram", placeholder: "@handle", category: "Social" },
    { key: "tiktok", label: "TikTok", placeholder: "@handle", category: "Social" },
  ],
  Developer: [
    { key: "gitlab", label: "GitLab", placeholder: "username", category: "Developer" },
    { key: "bitbucket", label: "Bitbucket", placeholder: "username", category: "Developer" },
    { key: "npm", label: "npm", placeholder: "npm username", category: "Developer" },
    { key: "crates", label: "crates.io", placeholder: "crates.io username", category: "Developer" },
    { key: "pypi", label: "PyPI", placeholder: "PyPI username", category: "Developer" },
    { key: "hackernews", label: "Hacker News", placeholder: "HN username", category: "Developer" },
    { key: "stackoverflow", label: "Stack Overflow", placeholder: "user ID", category: "Developer" },
  ],
  "Crypto / Web3": [
    { key: "ethereum", label: "Ethereum", placeholder: "0x address", category: "Crypto / Web3", canVerify: true },
    { key: "bitcoin", label: "Bitcoin", placeholder: "BTC address", category: "Crypto / Web3" },
    { key: "solana", label: "Solana", placeholder: "SOL address", category: "Crypto / Web3" },
    { key: "cosmos", label: "Cosmos", placeholder: "cosmos1... address", category: "Crypto / Web3" },
    { key: "nostr", label: "Nostr", placeholder: "npub or hex pubkey", category: "Crypto / Web3" },
    { key: "ens", label: "ENS", placeholder: "name.eth", category: "Crypto / Web3" },
    { key: "lens", label: "Lens Protocol", placeholder: "handle.lens", category: "Crypto / Web3" },
  ],
  Professional: [
    { key: "email", label: "Email", placeholder: "you@example.com", category: "Professional" },
    { key: "google", label: "Google", placeholder: "Google email", category: "Professional", canOAuth: true },
    { key: "apple", label: "Apple", placeholder: "Apple ID email", category: "Professional" },
    { key: "microsoft", label: "Microsoft", placeholder: "Microsoft email", category: "Professional" },
    { key: "orcid", label: "ORCID", placeholder: "0000-0000-0000-0000", category: "Professional" },
  ],
  Identity: [
    { key: "name", label: "Display Name", placeholder: "Your name", category: "Identity" },
    { key: "did", label: "DID (W3C)", placeholder: "did:method:identifier", category: "Identity" },
    { key: "keybase", label: "Keybase", placeholder: "username", category: "Identity" },
    { key: "pgp", label: "PGP", placeholder: "key fingerprint", category: "Identity" },
    { key: "fediverse", label: "Fediverse", placeholder: "user@instance", category: "Identity" },
  ],
  Agent: [
    { key: "agent", label: "AI Agent", placeholder: "provider.model", category: "Agent" },
    { key: "openrouter", label: "OpenRouter", placeholder: "openrouter/model-name", category: "Agent" },
    { key: "ollama", label: "Ollama (local)", placeholder: "model:tag", category: "Agent" },
  ],
};

function StatusDot({ verified, linked }: { verified: boolean; linked: boolean }) {
  if (!linked) {
    return (
      <span className="inline-flex h-2.5 w-2.5 rounded-full bg-muted-foreground/30" title="Not linked" />
    );
  }
  if (verified) {
    return (
      <span className="inline-flex h-2.5 w-2.5 rounded-full bg-emerald-500" title="Verified" />
    );
  }
  return (
    <span className="inline-flex h-2.5 w-2.5 rounded-full bg-amber-400" title="Linked (unverified)" />
  );
}

export default function IdentityPage() {
  const [contributorId, setContributorId] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [identities, setIdentities] = useState<Identity[]>([]);
  const [providers, setProviders] = useState<Record<string, ProviderInfo[]>>({});
  const [inputs, setInputs] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ text: string; type: "ok" | "error" } | null>(null);
  const [needsKey, setNeedsKey] = useState(false);
  const [heldKey, setHeldKey] = useState("");
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  // Load providers from API, fall back to static list
  useEffect(() => {
    fetch(`${API}/api/identity/providers`)
      .then((res) => res.json())
      .then((data) => {
        if (data.categories && Object.keys(data.categories).length > 0) {
          setProviders(data.categories);
        } else {
          setProviders(STATIC_PROVIDERS);
        }
      })
      .catch(() => {
        setProviders(STATIC_PROVIDERS);
      });
  }, []);

  // Load identity from the shared identity layer (the same keys /me uses).
  // The previous version read a stale localStorage key that never gets
  // written, so the page always rendered as if the visitor were anonymous.
  useEffect(() => {
    const ident = readIdentity();
    setContributorId(ident.contributorId);
    setName(ident.name);
    setEmail(ident.email);
    if (ident.contributorId) {
      loadIdentities(ident.contributorId);
    }
  }, []);

  const loadIdentities = useCallback(async (contributorId: string) => {
    if (!contributorId) return;
    try {
      const res = await fetch(`${API}/api/identity/${encodeURIComponent(contributorId)}`);
      if (res.ok) {
        const data = await res.json();
        setIdentities(data);
      }
    } catch {
      // Silently fail — identities are optional
    }
  }, []);

  const saveName = useCallback(() => {
    const trimmed = name.trim();
    if (!trimmed) return;
    // Save to the shared identity key the rest of the app reads.
    try {
      localStorage.setItem(NAME_KEY, trimmed);
    } catch {}
    setMessage({ text: "Name saved.", type: "ok" });
    setTimeout(() => setMessage(null), 2000);
  }, [name]);

  /** Make one change as this contributor, getting a key for the name first if it is free. */
  const change = useCallback(
    async (what: string, path: string, init: RequestInit): Promise<Response | null> => {
      if (!contributorId) return null;
      setBusy(what);
      setMessage(null);
      try {
        const signedIn = await signIn(contributorId, heldKey.trim() || undefined);
        if (!signedIn.ok) {
          setNeedsKey(signedIn.error === "name_held" || signedIn.error === "key_rejected");
          setMessage({ text: signedIn.message, type: "error" });
          return null;
        }
        setNeedsKey(false);
        setHeldKey("");
        const res = await fetch(`${API_AS_CONTRIBUTOR}${path}`, init);
        if (res.ok) return res;
        const err = await res.json().catch(() => ({}));
        setMessage({
          text: typeof err.detail === "string" ? err.detail : "That did not work. Check the value and try again.",
          type: "error",
        });
      } catch {
        setMessage({ text: "Network error.", type: "error" });
      } finally {
        setBusy(null);
      }
      return null;
    },
    [contributorId, heldKey],
  );

  const linkProvider = useCallback(
    async (provider: string) => {
      const value = inputs[provider]?.trim();
      if (!value) return;
      const done = await change(provider, "/api/identity/link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          contributor_id: contributorId,
          provider,
          provider_id: value,
          display_name: value,
        }),
      });
      if (!done) return;
      setMessage({ text: `${provider} linked.`, type: "ok" });
      setInputs((prev) => ({ ...prev, [provider]: "" }));
      await loadIdentities(contributorId);
    },
    [change, inputs, contributorId, loadIdentities],
  );

  const unlinkProvider = useCallback(
    async (provider: string) => {
      const path = `/api/identity/${encodeURIComponent(contributorId)}/${provider}`;
      if (!(await change(provider, path, { method: "DELETE" }))) return;
      setMessage({ text: `${provider} unlinked.`, type: "ok" });
      await loadIdentities(contributorId);
    },
    [change, contributorId, loadIdentities],
  );

  const startGitHubOAuth = useCallback(async () => {
    const path = `/api/identity/verify/github?contributor_id=${encodeURIComponent(contributorId)}`;
    const res = await change("github-oauth", path, { method: "POST" });
    if (!res) return;
    const data = await res.json();
    if (data.redirect_url) {
      window.location.href = data.redirect_url;
    } else {
      setMessage({ text: "GitHub sign-in is not set up here. Enter your username below.", type: "ok" });
    }
  }, [change, contributorId]);

  const getLinked = (provider: string): Identity | undefined =>
    identities.find((i) => i.provider === provider);

  const hasLinkedInCategory = (providerList: ProviderInfo[]): boolean =>
    providerList.some((p) => !!getLinked(p.key));

  const toggleCategory = (cat: string) =>
    setCollapsed((prev) => ({ ...prev, [cat]: !prev[cat] }));

  // Default-open categories: those with links, plus Social and Professional
  const isCategoryOpen = (cat: string, providerList: ProviderInfo[]): boolean => {
    if (collapsed[cat] !== undefined) return !collapsed[cat];
    if (cat === "Social" || cat === "Professional") return true;
    return hasLinkedInCategory(providerList);
  };

  const categories = Object.entries(providers);

  return (
    <main className="mx-auto max-w-4xl px-4 sm:px-6 lg:px-8 py-8 space-y-8">
      <header className="space-y-3">
        <h1 className="text-3xl font-bold tracking-tight">Your Identity</h1>
        <p className="text-muted-foreground max-w-2xl leading-relaxed">
          Link your accounts to get credit for your contributions across platforms.
          Nothing here is required &mdash; use whatever feels natural.
        </p>
        <div className="flex flex-wrap gap-3 text-sm">
          <Link
            href="/identity/keys"
            className="inline-flex items-center gap-1.5 rounded-full border border-purple-500/40 bg-purple-500/5 px-3 py-1 text-purple-300 hover:bg-purple-500/10 transition-colors"
          >
            <span>API keys</span>
            <span aria-hidden="true">→</span>
          </Link>
          <Link
            href="/pulse"
            className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/5 px-3 py-1 text-emerald-300 hover:bg-emerald-500/10 transition-colors"
          >
            <span>Pulse</span>
            <span aria-hidden="true">→</span>
          </Link>
        </div>
      </header>

      {message && (
        <div
          className={`rounded-xl border px-4 py-3 text-sm ${
            message.type === "ok"
              ? "border-emerald-500/30 bg-emerald-500/5 text-emerald-700 dark:text-emerald-300"
              : "border-red-500/30 bg-red-500/5 text-red-700 dark:text-red-300"
          }`}
        >
          {message.text}
        </div>
      )}

      {needsKey && (
        <label className="block space-y-2 text-sm">
          <span>Your API key for {contributorId}</span>
          <input
            type="password"
            value={heldKey}
            onChange={(e) => setHeldKey(e.target.value)}
            placeholder="cc_..."
            autoComplete="off"
            spellCheck={false}
            className="w-full rounded-xl border border-border/50 bg-background px-4 py-2.5 font-mono focus:outline-none focus:ring-2 focus:ring-ring"
          />
          <span className="block text-muted-foreground">
            Enter it, then repeat what you were doing. This browser remembers it from then on.
          </span>
        </label>
      )}

      {/* You are — read-out of what the body already knows about this cell */}
      {contributorId ? (
        <section className="rounded-2xl border border-amber-500/30 bg-amber-500/5 p-5 md:p-6 space-y-2">
          <p className="text-[11px] uppercase tracking-[0.18em] font-semibold text-amber-500">
            You are
          </p>
          <p className="text-base text-stone-200">
            <span className="font-medium">{name || "(no display name yet)"}</span>
            {email ? (
              <>
                {" "}
                <span className="text-muted-foreground">·</span>{" "}
                <span className="text-stone-300">{email}</span>
              </>
            ) : null}
          </p>
          <p className="text-xs text-muted-foreground font-mono">
            contributor_id: {contributorId}
          </p>
          <p className="text-sm text-muted-foreground italic pt-1">
            Your identity is held in the body's graph. Linking accounts below
            gathers your work across platforms onto this single cell.
          </p>
        </section>
      ) : (
        <section className="rounded-2xl border border-border/30 bg-card/30 p-5 md:p-6 space-y-2">
          <p className="text-[11px] uppercase tracking-[0.18em] font-semibold text-muted-foreground">
            No identity yet
          </p>
          <p className="text-sm text-muted-foreground">
            You haven't graduated to a contributor yet. Visit{" "}
            <Link href="/me" className="text-amber-400 hover:text-amber-300">
              /me
            </Link>{" "}
            to begin, or{" "}
            <Link href="/with-us" className="text-amber-400 hover:text-amber-300">
              /with-us
            </Link>{" "}
            to read the open invitation first.
          </p>
        </section>
      )}

      {/* Your Name */}
      <section className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 md:p-6 space-y-4">
        <h2 className="text-lg font-semibold">Your name</h2>
        <p className="text-sm text-muted-foreground">
          This is your contributor identity on the Coherence Network. All linked
          accounts will be associated with this name.
        </p>
        <div className="flex gap-3">
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="your-name"
            className="flex-1 rounded-xl border border-border/50 bg-background px-4 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          />
          <button
            onClick={saveName}
            disabled={!name.trim()}
            className="rounded-xl bg-primary px-5 py-2.5 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40 transition-colors"
          >
            Save
          </button>
        </div>
      </section>

      {/* Link Accounts — categorized */}
      <section className="space-y-6">
        <h2 className="text-lg font-semibold">Link accounts</h2>
        {categories.map(([cat, providerList]) => {
          const open = isCategoryOpen(cat, providerList);
          const linkedCount = providerList.filter((p) => !!getLinked(p.key)).length;
          return (
            <div key={cat}>
              <button
                onClick={() => toggleCategory(cat)}
                className="flex w-full items-center justify-between py-2 text-sm font-medium text-muted-foreground hover:text-foreground transition-colors"
              >
                <span>
                  {cat}
                  <span className="ml-2 text-xs text-muted-foreground/80">
                    {linkedCount > 0 && `${linkedCount} linked`}
                  </span>
                </span>
                <span className="text-xs">{open ? "\u25B2" : "\u25BC"}</span>
              </button>
              {open && (
                <div className="grid gap-4 sm:grid-cols-2 mt-2">
                  {providerList.map((p) => {
                    const linked = getLinked(p.key);
                    return (
                      <div
                        key={p.key}
                        className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-3"
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            <StatusDot verified={linked?.verified ?? false} linked={!!linked} />
                            <h3 className="font-medium">{p.label}</h3>
                          </div>
                          {linked && (
                            <button
                              onClick={() => unlinkProvider(p.key)}
                              disabled={busy === p.key}
                              className="text-xs text-muted-foreground hover:text-foreground transition-colors"
                            >
                              Unlink
                            </button>
                          )}
                        </div>
                        {linked ? (
                          <div className="rounded-xl bg-muted/30 px-3 py-2 text-sm">
                            <span className="font-mono text-foreground/80">{linked.provider_id}</span>
                            {linked.verified && (
                              <span className="ml-2 inline-flex items-center rounded-full bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-600 dark:text-emerald-400">
                                verified
                              </span>
                            )}
                          </div>
                        ) : (
                          <div className="space-y-2">
                            {p.canOAuth && p.key === "github" && (
                              <button
                                onClick={startGitHubOAuth}
                                disabled={!contributorId || busy === "github-oauth"}
                                className="w-full rounded-xl border border-border/50 bg-muted/20 px-4 py-2 text-sm hover:bg-muted/40 disabled:opacity-40 transition-colors"
                              >
                                {busy === "github-oauth" ? "Redirecting..." : "Connect with GitHub"}
                              </button>
                            )}
                            <div className="flex gap-2">
                              <input
                                type="text"
                                value={inputs[p.key] || ""}
                                onChange={(e) =>
                                  setInputs((prev) => ({ ...prev, [p.key]: e.target.value }))
                                }
                                placeholder={p.placeholder}
                                className="flex-1 rounded-xl border border-border/50 bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                              />
                              <button
                                onClick={() => linkProvider(p.key)}
                                disabled={!contributorId || !inputs[p.key]?.trim() || busy === p.key}
                                className="rounded-xl bg-primary/80 px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary disabled:opacity-40 transition-colors"
                              >
                                {busy === p.key ? "..." : "Link"}
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </section>

      {/* Legend */}
      <footer className="flex items-center gap-6 text-xs text-muted-foreground/80 pt-4">
        <span className="flex items-center gap-1.5">
          <span className="inline-flex h-2 w-2 rounded-full bg-emerald-500" /> Verified
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-flex h-2 w-2 rounded-full bg-amber-400" /> Linked
        </span>
        <span className="flex items-center gap-1.5">
          <span className="inline-flex h-2 w-2 rounded-full bg-muted-foreground/30" /> Not linked
        </span>
      </footer>
    </main>
  );
}
