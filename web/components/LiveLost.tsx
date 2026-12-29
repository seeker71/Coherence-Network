"use client";

import { useT } from "@/components/MessagesProvider";
import { useLiveLost } from "@/lib/live";

/** Says that a page that keeps itself up to date cannot do so right now. */
export function LiveLost() {
  const t = useT();
  return (
    <div role="status">
      {useLiveLost() && (
        <p className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-2 text-sm text-amber-800 dark:text-amber-200">
          {t("autoRefresh.lost")}
        </p>
      )}
    </div>
  );
}
