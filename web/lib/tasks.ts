import { formatCount } from "@/lib/humanize";

/** GET /api/agent/tasks/count */
export type TaskCounts = {
  total: number;
  by_status: Record<string, number>;
  /** With changed_within_hours: how many of each status changed within them, and when the last one did. */
  changed?: Record<string, number>;
  last_changed?: Record<string, string>;
};

export const READY = ["pending", "queued"];
export const IN_PROGRESS = ["running", "claimed", "in_progress"];
export const NOT_FINISHED = ["failed", "timed_out"];
export const NEEDS_ATTENTION = ["failed", "needs_decision"];

/** How many tasks have one of these statuses, as shown to people: a dash when it is not known. */
export function countOf(counts: TaskCounts | null, statuses: string[]): string {
  return sumOf(counts?.by_status, statuses);
}

/** The number itself, or null when it is not known. */
export function numberOf(counts: TaskCounts | null, statuses: string[]): number | null {
  return counts && statuses.reduce((sum, status) => sum + (counts.by_status[status] ?? 0), 0);
}

/** The same for those that changed lately. */
export function changedOf(counts: TaskCounts | null, statuses: string[]): string {
  return sumOf(counts?.changed, statuses);
}

/** When the last task with one of these statuses changed. */
export function lastOf(counts: TaskCounts | null, statuses: string[]): string | null {
  const times = statuses.map((status) => counts?.last_changed?.[status]).filter((at): at is string => Boolean(at));
  return times.sort((a, b) => Date.parse(b) - Date.parse(a))[0] ?? null;
}

function sumOf(byStatus: Record<string, number> | undefined, statuses: string[]): string {
  if (!byStatus) return "–";
  return formatCount(statuses.reduce((sum, status) => sum + (byStatus[status] ?? 0), 0));
}

/** A row of the task list (view=row) names its idea; a whole task says it in its context. */
export function taskIdea(task: {
  idea_id?: string | null;
  idea_name?: string | null;
  context?: Record<string, unknown> | null;
}): { ideaId: string; ideaName: string } | null {
  const ideaId = String(task.idea_id || task.context?.idea_id || "").trim();
  if (!ideaId) return null;
  return { ideaId, ideaName: String(task.idea_name || task.context?.idea_name || "").trim() };
}
