import type { ActivityEvent } from "@/app/pipeline/data";
import { readJson } from "@/lib/fetch";
import type { LiveRead } from "@/lib/live";
import { readActiveWorkspaceFromCookie, withWorkspaceScope } from "@/lib/workspace";

/** Where one kind of task stands: what waits now, and what finished within the window. */
export type Phase = {
  completed: number;
  failed: number;
  success_rate: number | null;
  pending: number;
  running: number;
  needs_decision: number;
  last_finished: string | null;
};

export type IdeaAtWork = { idea_id: string; idea_name: string; completed_phases?: string[]; failed_phases?: string[] };

export type Decision = {
  task_id: string;
  task_type: string;
  idea_name: string;
  decision_prompt: string;
  updated_at: string | null;
};

/** GET /api/pipeline/pulse */
export type Pulse = {
  window_days: number;
  phase_stats: Record<string, Phase>;
  bottleneck: { type: string | null; phase: string | null };
  ideas: {
    total_in_portfolio: number;
    without_spec: number;
    advancing_count: number;
    stuck_count: number;
    full_cycle_count: number;
    advancing: IdeaAtWork[];
    stuck: IdeaAtWork[];
  };
  needs_decision: Decision[];
  needs_decision_count: number;
};

/** A phone or another device that senses for the network. */
export type Device = {
  organ_id: string;
  organ_kind: string;
  display_name?: string;
  dwelling_name?: string;
  discovery_state?: string;
  battery_level_ppm?: number;
  last_seen_at: string;
};

const LOG_LINES = 50;

export const readPulse: LiveRead<Pulse> = (signal, onMark) =>
  readJson(withWorkspaceScope("/api/pipeline/pulse", readActiveWorkspaceFromCookie()), signal, { onMark });

export const readDevices: LiveRead<Device[]> = async (signal) =>
  (await readJson<{ items: Device[] }>("/api/hati/mesh/organs?limit=80", signal)).items;

/** What the worker of one task said, the first word first. */
export const readTaskLog = (taskId: string): LiveRead<ActivityEvent[]> => async (signal, onMark) => {
  const path = `/api/agent/tasks/activity?limit=${LOG_LINES}&heartbeats=false&task_id=${encodeURIComponent(taskId)}`;
  return (await readJson<{ items: ActivityEvent[] }>(path, signal, { onMark })).items.reverse();
};
