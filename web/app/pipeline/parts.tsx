"use client";

import { useT } from "@/components/MessagesProvider";
import { useAgo } from "@/lib/ago";
import type { LiveData } from "@/lib/live";

export const PANEL = "rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30";

/** What there is to say about a part besides its data: that it is loading, or that it could not be. */
export function PartState({ of: part, loading }: { of: LiveData<unknown>; loading?: string }) {
  const t = useT();
  const ago = useAgo();
  return (
    // Always there, so that a screen reader hears the words that come into it.
    <div role="status">
      {part.failed ? (
        <p className="py-2 text-sm text-amber-700 dark:text-amber-300">
          {part.data === null ? t("pipeline.partFailed") : t("pipeline.partOld", { time: ago(part.at) })}
        </p>
      ) : (
        part.data === null && loading && <p className="py-4 text-center text-sm text-muted-foreground">{loading}</p>
      )}
    </div>
  );
}

export function Stat({ label, value, note }: { label: string; value: React.ReactNode; note?: string }) {
  return (
    <div className={`${PANEL} space-y-1 p-4`}>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-2xl font-light tabular-nums text-foreground">{value}</p>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </div>
  );
}
