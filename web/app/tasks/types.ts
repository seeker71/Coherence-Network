export type AgentTask = {
  id: string;
  status: string;
  task_type: string;
  direction: string;
  model?: string;
  output?: string | null;
  current_step?: string | null;
  /** Only in a whole task; a row of the list names its idea itself. */
  context?: Record<string, unknown> | null;
  idea_id?: string | null;
  idea_name?: string | null;
  claimed_by?: string | null;
  created_at?: string;
  updated_at?: string;
};

export type RuntimeEvent = {
  id: string;
  recorded_at?: string;
  endpoint: string;
  method?: string;
  status_code: number;
  idea_id?: string | null;
  origin_idea_id?: string | null;
  metadata?: Record<string, unknown> | null;
};

export type TaskListResponse = {
  tasks?: AgentTask[];
  total?: number;
  /** The live mark of tasks these rows stand for. */
  mark?: string | null;
};

export type TaskLogResponse = {
  task_id: string;
  log?: string;
};

export type EvidenceIdeaRow = {
  ideaId: string;
  ideaName?: string;
  source: string;
};

export type EvidenceEventRow = {
  id: string;
  recordedAt?: string;
  endpoint: string;
  statusCode: number;
  trackingKind: string;
  finalStatus: string;
  reviewPassFail: string;
  verifiedAssertions: string;
  infrastructureCostUsd: number;
  externalProviderCostUsd: number;
  totalCostUsd: number;
};
