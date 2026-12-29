import { formatCount } from "@/lib/humanize";

/** GET /api/agent/tasks/count */
export type TaskCounts = {
  total: number;
  by_status: Record<string, number>;
};

export const READY = ["pending", "queued"];
export const IN_PROGRESS = ["running", "claimed", "in_progress"];
export const NEEDS_ATTENTION = ["failed", "needs_decision"];

/** How many tasks have one of these statuses, as shown to people: a dash when it is not known. */
export function countOf(counts: TaskCounts | null, statuses: string[]): string {
  if (!counts) return "–";
  return formatCount(statuses.reduce((sum, status) => sum + (counts.by_status[status] ?? 0), 0));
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
