"use client";

/** NodeHistory — a quiet line that opens what was changed here, and lets an earlier state come back. */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useT } from "@/components/MessagesProvider";
import { useSignedInName } from "@/components/identity/SignIn";
import { TendingNote } from "@/components/presence/TendingNote";
import { bringBack, readHistory, type NodeChange } from "@/lib/node-history";

export function NodeHistory({ nodeId, onRestored }: { nodeId: string; onRestored?: () => void }) {
  const t = useT();
  const [changes, setChanges] = useState<NodeChange[] | null>(null);
  const [state, setState] = useState<"closed" | "reading" | "open" | "unread">("closed");
  const [answer, setAnswer] = useState<Response | null>(null);
  const router = useRouter();

  async function read() {
    const told = await readHistory(nodeId);
    setChanges(told);
    setState(told ? "open" : "unread");
  }

  async function restore(number: number) {
    const res = await bringBack(nodeId, number).catch(() => Response.error());
    setAnswer(res);
    if (!res.ok) return;
    await read();
    router.refresh();
    onRestored?.();
  }

  return (
    <div className="text-xs text-muted-foreground">
      <button
        type="button"
        aria-expanded={state !== "closed"}
        onClick={() => {
          if (state !== "closed") return setState("closed");
          setAnswer(null);
          setState("reading");
          void read();
        }}
        className="hover:text-foreground"
      >
        {t("tending.whatChanged")} {state === "closed" ? "▸" : "▾"}
      </button>
      {state !== "closed" && (
        <div className="mt-3 space-y-3">
          {state === "reading" && <p>…</p>}
          {state === "unread" && <p role="alert">{t("tending.unread")}</p>}
          {state === "open" && <ChangeList changes={changes ?? []} onRestore={restore} />}
          <TendingNote answer={answer} />
          {answer?.ok && <p role="status">{t("tending.broughtBack")}</p>}
        </div>
      )}
    </div>
  );
}

export function ChangeList({
  changes,
  onRestore,
}: {
  changes: NodeChange[];
  onRestore: (number: number) => Promise<void> | void;
}) {
  const t = useT();
  const locale = useLocale();
  const signedInAs = useSignedInName();
  const [busy, setBusy] = useState(false);
  if (changes.length === 0) return <p>{t("tending.nothingYet")}</p>;

  return (
    <ol className="space-y-3">
      {changes.map((change) => (
        <li key={change.number} className="space-y-1 border-l border-border/50 pl-3">
          <p>
            {change.when && (
              <time dateTime={change.when}>
                {new Date(change.when).toLocaleString(locale, { dateStyle: "medium", timeStyle: "short" })}
              </time>
            )}
            {" · "}
            <span className="text-foreground/85">{change.who || t("tending.someone")}</span>
            {change.fields.length > 0 && ` · ${change.fields.map((field) => field.name).join(", ")}`}
          </p>
          {change.fields.filter((field) => field.before).map((field) => (
            <p key={field.name} className="line-clamp-3 break-words">
              {t("tending.before", { field: field.name })} {field.before}
            </p>
          ))}
          {signedInAs && change.canReturn && (
            <button
              type="button"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                await onRestore(change.number);
                setBusy(false);
              }}
              className="text-[hsl(var(--primary))] hover:underline disabled:opacity-50"
            >
              {t("tending.bringBack")}
            </button>
          )}
        </li>
      ))}
    </ol>
  );
}
