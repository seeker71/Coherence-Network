"use client";

import Link from "next/link";

import { useT } from "@/components/MessagesProvider";
import { useAgo } from "@/lib/ago";
import type { LiveData } from "@/lib/live";
import { IN_PROGRESS, lastOf, NOT_FINISHED, numberOf, type TaskCounts } from "@/lib/tasks";

import { taskWords } from "./ActivitySection";
import type { ActivityEvent } from "./data";
import { PANEL, PartState } from "./parts";

export function RunningSection({ running, counts }: { running: LiveData<ActivityEvent[]>; counts: TaskCounts | null }) {
  const t = useT();
  const ago = useAgo();
  const ended = lastOf(counts, ["completed", ...NOT_FINISHED]);
  // What runs is known from its workers, which a server that just started has not heard yet.
  const marked = numberOf(counts, IN_PROGRESS);
  return (
    <section className={`${PANEL} space-y-3 p-5`}>
      <h2 className="text-lg font-medium">{t("pipeline.executingNow")}</h2>
      <PartState of={running} loading={t("pipeline.loadingActivity")} />
      {running.data?.length === 0 && marked !== null && (
        <p className="text-sm text-muted-foreground">
          {marked > 0 ? t("pipeline.unheardRunning", { n: marked }) : t("pipeline.nothingRunning")}{" "}
          {marked === 0 && ended && t("pipeline.lastFinished", { time: ago(ended) })}
        </p>
      )}
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {running.data?.map((task) => (
          <li key={task.task_id}>
            <Link
              href={`/tasks/${encodeURIComponent(task.task_id)}`}
              className="block rounded-xl border border-amber-500/30 bg-card/60 p-4 transition-all duration-200 hover:border-amber-500/60"
            >
              <p className="line-clamp-1 text-sm font-medium text-foreground">{taskWords(task)}</p>
              <p className="mt-0.5 text-xs text-muted-foreground">
                {[task.node_name, task.provider, ago(task.started_at ?? task.timestamp)].filter(Boolean).join(" · ")}
              </p>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
