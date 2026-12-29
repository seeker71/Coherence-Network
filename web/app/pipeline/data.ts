import { readJson } from "@/lib/fetch";
import type { LiveRead } from "@/lib/live";
import type { TaskCounts } from "@/lib/tasks";
import { readActiveWorkspaceFromCookie, withWorkspaceScope } from "@/lib/workspace";

export type NetworkNode = {
  node_id: string;
  hostname: string;
  os_type: string;
  providers: string[];
  /** "offline" once the node missed three of its own heartbeats, else what it said last. */
  status: string;
  last_seen_at: string;
  capabilities: {
    system_metrics?: { cpu_percent?: number; memory_percent?: number };
    git?: { local_sha: string; branch: string; up_to_date: string };
  };
  streak?: { total_resolved: number; success_rate: number | null };
};

export type ActivityEvent = {
  id: string;
  task_id: string;
  node_name: string;
  provider: string;
  event_type: string;
  data: { idea_id?: string; idea_name?: string; task_type?: string; duration_s?: number };
  timestamp: string;
  /** Of a task that is running: when it was first heard of. */
  started_at?: string;
};

export type ProviderRun = { success: boolean; task_type: string; timestamp: string };

export type ProviderStats = {
  providers: Record<
    string,
    {
      total_runs: number;
      last_5_rate: number;
      last_5_runs: ProviderRun[];
      avg_duration_s: number;
      selection_probability: number;
      blocked: boolean;
    }
  >;
  summary: { total_providers: number; healthy_providers: number };
  alerts: Array<{ provider: string; metric: string; value: number; message: string }>;
};

export type TaskRow = {
  id: string;
  direction: string;
  status: string;
  idea_name?: string | null;
  updated_at?: string | null;
};

const EVENTS_SHOWN = 50;
const TASKS_SHOWN = 10;

export const isHere = (node: NetworkNode) => node.status !== "offline";

export const readNodes: LiveRead<NetworkNode[]> = async (signal, onMark) => {
  const nodes = await readJson<NetworkNode[]>("/api/federation/nodes", signal, { onMark });
  return nodes.sort((a, b) => Date.parse(b.last_seen_at) - Date.parse(a.last_seen_at));
};

export const readRunning: LiveRead<ActivityEvent[]> = (signal, onMark) =>
  readJson("/api/agent/tasks/active", signal, { onMark });

/** The latest event first, without a worker's "still at it": what is running says that. */
export const readActivity: LiveRead<ActivityEvent[]> = async (signal, onMark) => {
  const path = `/api/agent/tasks/activity?limit=${EVENTS_SHOWN}`;
  const { items } = await readJson<{ items: ActivityEvent[] }>(path, signal, { onMark });
  return items.filter((event) => event.event_type !== "heartbeat");
};

export const readProviders: LiveRead<ProviderStats> = (signal, onMark) =>
  readJson("/api/providers/stats", signal, { onMark });

export const readCounts: LiveRead<TaskCounts> = (signal, onMark) =>
  readJson(
    withWorkspaceScope("/api/agent/tasks/count?changed_within_hours=24", readActiveWorkspaceFromCookie()),
    signal,
    { onMark },
  );

export const readLastChanged: LiveRead<TaskRow[]> = async (signal, onMark) => {
  const path = withWorkspaceScope(`/api/agent/tasks?view=row&order=changed&limit=${TASKS_SHOWN}`, readActiveWorkspaceFromCookie());
  const { tasks, mark } = await readJson<{ tasks: TaskRow[]; mark: string | null }>(path, signal);
  onMark(mark);
  return tasks;
};
