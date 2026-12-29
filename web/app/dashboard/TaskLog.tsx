"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { taskWords } from "@/app/pipeline/ActivitySection";
import type { ActivityEvent } from "@/app/pipeline/data";
import { PANEL, PartState } from "@/app/pipeline/parts";
import { useLocale, useT } from "@/components/MessagesProvider";
import { type LiveData, useLiveData } from "@/lib/live";

import { readTaskLog } from "./data";

const said = (event: ActivityEvent) => {
  const { message, preview } = event.data as { message?: string; preview?: string };
  return message || preview || "";
};

function Log({ taskId }: { taskId: string }) {
  const t = useT();
  const lang = useLocale();
  const log = useLiveData("activity", useMemo(() => readTaskLog(taskId), [taskId]));
  const box = useRef<HTMLOListElement>(null);
  const follows = useRef(true);
  useEffect(() => {
    // Whoever scrolled up to read is left there.
    if (follows.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [log.data]);
  return (
    <>
      <PartState of={log} loading={t("common.loading")} />
      <ol
        ref={box}
        tabIndex={0}
        aria-label={t("dashboard.log")}
        onScroll={({ currentTarget: at }) => (follows.current = at.scrollHeight - at.scrollTop - at.clientHeight < 24)}
        className="max-h-56 space-y-1 overflow-y-auto font-mono text-xs"
      >
        {log.data?.map((event) => (
          <li key={event.id} className="flex gap-3">
            <time dateTime={event.timestamp} className="shrink-0 text-muted-foreground">
              {new Date(event.timestamp).toLocaleTimeString(lang)}
            </time>
            <span className="min-w-0 break-words">{said(event) || t(`pipeline.said.${event.event_type}`)}</span>
          </li>
        ))}
      </ol>
    </>
  );
}

/** What the workers of the running tasks say, one task at a time. */
export function TaskLog({ running }: { running: LiveData<ActivityEvent[]> }) {
  const t = useT();
  const [chosen, setChosen] = useState<string | null>(null);
  const tasks = running.data ?? [];
  // A task that ended while someone read its log stays until they choose another.
  const taskId = chosen ?? tasks[0]?.task_id;
  if (!taskId) return null;
  return (
    <section className={`${PANEL} space-y-3 p-5`}>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-2 text-lg font-medium">{t("dashboard.log")}</h2>
        {tasks.map((task) => (
          <button
            key={task.task_id}
            type="button"
            aria-pressed={task.task_id === taskId}
            onClick={() => setChosen(task.task_id)}
            className="max-w-56 truncate rounded-lg border border-border/30 px-3 py-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground aria-pressed:bg-accent/60 aria-pressed:text-foreground"
          >
            {taskWords(task)}
          </button>
        ))}
      </div>
      <Log key={taskId} taskId={taskId} />
    </section>
  );
}
