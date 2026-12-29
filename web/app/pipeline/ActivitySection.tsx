"use client";

import Link from "next/link";

import { useT } from "@/components/MessagesProvider";
import { useAgo } from "@/lib/ago";
import { humanizeStatus } from "@/lib/humanize";
import { type LiveData, useLiveData } from "@/lib/live";

import { type ActivityEvent, readLastChanged } from "./data";
import { PANEL, PartState } from "./parts";

function eventColor(what: string): string {
  if (what === "completed") return "bg-emerald-400";
  if (what === "failed" || what === "timeout" || what === "timed_out") return "bg-red-400";
  if (what === "executing" || what === "progress" || what === "needs_decision") return "bg-amber-400";
  return "bg-muted-foreground/40";
}

function took(seconds: number): string {
  const whole = Math.round(seconds);
  return whole < 60 ? `${whole}s` : `${Math.floor(whole / 60)}m ${whole % 60}s`;
}

/** What a task is about, in the words closest to a person that are known. */
export function taskWords({ task_id, data }: ActivityEvent): string {
  const idea = data.idea_name || data.idea_id?.replace(/-/g, " ");
  return [data.task_type, idea || task_id.slice(0, 8)].filter(Boolean).join(": ");
}

const EVENTS = ["claimed", "executing", "progress", "output", "completed", "failed", "timeout"];
const STATES = ["pending", "running", "needs_decision", "timed_out"];

function Line({ taskId, what, words, more, at }: { taskId: string; what: string; words: string; more?: string; at: string }) {
  const t = useT();
  return (
    <li className="flex items-center gap-2 text-xs text-muted-foreground">
      <span aria-hidden className={`h-1.5 w-1.5 shrink-0 rounded-full ${eventColor(what)}`} />
      <Link href={`/tasks/${encodeURIComponent(taskId)}`} className="min-w-0 truncate py-0.5 text-foreground/90 hover:text-foreground">
        {words}
      </Link>
      <span className="shrink-0">{[...EVENTS, ...STATES].includes(what) ? t(`pipeline.said.${what}`) : humanizeStatus(what)}</span>
      {more && <span className="hidden shrink-0 sm:inline">{more}</span>}
      <span className="ml-auto shrink-0 tabular-nums">{at}</span>
    </li>
  );
}

/** The log of the workers starts anew with the server; the tasks remember. */
function LastChangedTasks() {
  const t = useT();
  const ago = useAgo();
  const tasks = useLiveData("tasks", readLastChanged);
  return (
    <div className="space-y-3">
      <PartState of={tasks} loading={t("pipeline.loadingActivity")} />
      {tasks.data && (
        <p className="text-sm text-muted-foreground">
          {tasks.data.length > 0 ? t("pipeline.noActivity") : t("pipeline.noTaskChanged")}
        </p>
      )}
      <ul className="space-y-1.5">
        {tasks.data?.map((task) => (
          <Line key={task.id} taskId={task.id} what={task.status} words={task.idea_name || task.direction} at={ago(task.updated_at)} />
        ))}
      </ul>
    </div>
  );
}

export function ActivitySection({ activity }: { activity: LiveData<ActivityEvent[]> }) {
  const t = useT();
  const ago = useAgo();
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-medium">{t("pipeline.activityStream")}</h2>
      <div className={`${PANEL} max-h-96 overflow-y-auto p-4`}>
        <PartState of={activity} loading={t("pipeline.loadingActivity")} />
        {activity.data?.length === 0 && <LastChangedTasks />}
        <ul className="space-y-1.5">
          {activity.data?.map((event) => (
            <Line
              key={event.id}
              taskId={event.task_id}
              what={event.event_type}
              words={taskWords(event)}
              more={[
                event.node_name,
                event.provider,
                typeof event.data.duration_s === "number" && took(event.data.duration_s),
              ].filter(Boolean).join(" · ")}
              at={ago(event.timestamp)}
            />
          ))}
        </ul>
      </div>
    </section>
  );
}
