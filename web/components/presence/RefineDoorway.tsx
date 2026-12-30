"use client";

/**
 * RefineDoorway — the way to update what this presence carries.
 *
 * Everyone tends what is shared here: whoever has a name here finds the
 * way in, and others are invited to choose one. The data this page
 * renders comes from primary signals on the graph node — image,
 * description, presence URLs across platforms, relationship edges.
 * Refining that primary data is what changes the page.
 */

import Link from "next/link";
import { useT } from "@/components/MessagesProvider";
import { useSignedInName } from "@/components/identity/SignIn";
import { NodeHistory } from "./NodeHistory";
import type { PresenceIdentity } from "./PresencePage";

export function RefineDoorway({
  identity,
  onRestored,
}: {
  identity: PresenceIdentity;
  onRestored?: () => void;
}) {
  const t = useT();
  const signedInAs = useSignedInName();
  // Slug-based edit URL when the graph node carries a slug; else
  // the id form (the route resolves both).
  const idForUrl = encodeURIComponent(identity.id);
  const editHref = identity.slug
    ? `/people/${identity.slug}/edit`
    : `/people/${idForUrl}/edit`;
  return (
    <section>
      <div className="rounded-2xl border border-[hsl(var(--primary)/0.25)] bg-[hsl(var(--primary)/0.04)] p-5">
        <p className="text-[10px] uppercase tracking-[0.18em] font-semibold text-[hsl(var(--primary))] mb-1.5">
          {t("tending.title")}
        </p>
        <p className="text-sm text-foreground/85 leading-relaxed">
          {signedInAs ? t("tending.body", { name: identity.name }) : t("tending.invite")}
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <Link
            href={signedInAs ? editHref : "/welcome"}
            className="inline-flex items-center gap-1.5 rounded-full border border-[hsl(var(--primary)/0.45)] bg-[hsl(var(--primary)/0.1)] px-3.5 py-1.5 text-xs font-medium text-[hsl(var(--primary))] hover:bg-[hsl(var(--primary)/0.18)] transition-colors"
          >
            {signedInAs ? t("tending.refine") : t("tending.chooseName")}
          </Link>
          {identity.claimed === false && (
            <Link
              href={editHref}
              className="inline-flex items-center gap-1.5 rounded-full border border-border/50 px-3.5 py-1.5 text-xs text-muted-foreground hover:text-foreground hover:border-border transition-colors"
            >
              {t("presence.thisIsMe")} →
            </Link>
          )}
        </div>
        <div className="mt-4">
          <NodeHistory nodeId={identity.id} onRestored={onRestored} />
        </div>
      </div>
    </section>
  );
}
