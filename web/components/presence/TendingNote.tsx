"use client";

import Link from "next/link";
import { useT } from "@/components/MessagesProvider";

/** What an answer to a change says when it was not kept; nothing when it was. */
export function TendingNote({ answer }: { answer: Response | null }) {
  const t = useT();
  if (!answer || answer.ok) return null;
  if (answer.status !== 401) {
    return (
      <span role="alert" className="text-xs text-amber-700 dark:text-amber-300">
        {t(answer.status === 403 ? "tending.theirOwn" : "tending.notKept")}
      </span>
    );
  }
  return (
    <span role="alert" className="text-xs text-amber-700 dark:text-amber-300">
      {t("tending.nameFirst")}{" "}
      <Link href="/welcome" target="_blank" className="underline">
        {t("tending.chooseName")}
      </Link>
    </span>
  );
}
