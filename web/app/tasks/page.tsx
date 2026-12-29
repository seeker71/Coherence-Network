"use client";

import Link from "next/link";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";

import { useLive } from "@/lib/live";
import { countOf, IN_PROGRESS, NEEDS_ATTENTION, READY, taskIdea, type TaskCounts } from "@/lib/tasks";
import { withWorkspaceScope, readActiveWorkspaceFromCookie } from "@/lib/workspace";
import { LiveLost } from "@/components/LiveLost";
import { useT } from "@/components/MessagesProvider";

import { EvidenceTrail } from "./EvidenceTrail";
import { TasksListSection } from "./TasksListSection";
import type { AgentTask, RuntimeEvent, TaskListResponse, TaskLogResponse } from "./types";
import {
  asRecord,
  DEFAULT_PAGE_SIZE,
  describeTaskStatus,
  EVENTS_LIMIT,
  EVENTS_TIMEOUT_MS,
  fetchWithTimeout,
  MAX_PAGE_SIZE,
  parsePositiveInt,
} from "./utils";

function toNumber(value: unknown): number {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value.trim());
    if (Number.isFinite(parsed)) return parsed;
  }
  return 0;
}

type ActivityEvent = {
  id: string;
  task_id: string;
  node_id: string;
  node_name: string;
  provider: string;
  event_type: string;
  data: Record<string, unknown>;
  timestamp: string;
};

type Card = {
  id: string;
  task: AgentTask | null;
  log: string;
  events: RuntimeEvent[];
  eventsWarning: string | null;
  ideaNames: Record<string, string>;
};

type Shown = {
  rows: AgentTask[];
  total: number;
  offset: number;
  card: Card | null;
  mark?: string | null;
  /** Something is missing that another try may bring. */
  incomplete?: boolean;
};

const NO_EVENTS: RuntimeEvent[] = [];
const NO_NAMES: Record<string, string> = {};
const NOTHING: Shown = { rows: [], total: 0, offset: 0, card: null };
const RUNNING_CARD_FRESH_FOR_MS = 10_000;

function elapsed(timestamp: string): string {
  const ms = Date.now() - new Date(timestamp).getTime();
  if (!Number.isFinite(ms) || ms < 0) return "just now";
  const s = Math.floor(ms / 1000);
  if (s < 60) return `${s}s elapsed`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${s % 60}s elapsed`;
  return `${Math.floor(m / 60)}h ${m % 60}m elapsed`;
}

/** Counts on by itself; it asks the server for nothing. */
function Elapsed({ since }: { since: string }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => tick((n) => n + 1), 1_000);
    return () => window.clearInterval(timer);
  }, []);
  return <>{elapsed(since)}</>;
}

function TasksPageContent() {
  const t = useT();
  const searchParams = useSearchParams();
  // What is shown changes as one, so rows, their numbering and an open card always belong together.
  const [shown, setShown] = useState<Shown>(NOTHING);
  const [counts, setCounts] = useState<TaskCounts | null>(null);
  const [activeTasks, setActiveTasks] = useState<ActivityEvent[]>([]);
  const [recentActivity, setRecentActivity] = useState<ActivityEvent[]>([]);
  const [status, setStatus] = useState<"loading" | "ok" | "error">("loading");
  const [error, setError] = useState<string | null>(null);
  const shownRef = useRef<Shown>(NOTHING);

  const statusFilter = useMemo(() => (searchParams.get("status") || "").trim(), [searchParams]);
  const typeFilter = useMemo(() => (searchParams.get("task_type") || "").trim(), [searchParams]);
  const taskIdFilter = useMemo(() => (searchParams.get("task_id") || "").trim(), [searchParams]);
  const pageSize = useMemo(
    () => Math.max(1, Math.min(parsePositiveInt(searchParams.get("page_size"), DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE)),
    [searchParams],
  );
  const page = useMemo(() => parsePositiveInt(searchParams.get("page"), 1), [searchParams]);
  const offset = useMemo(() => (page - 1) * pageSize, [page, pageSize]);

  const loadCounts = useCallback(async (signal: AbortSignal) => {
    const params = new URLSearchParams();
    if (typeFilter) params.set("task_type", typeFilter);
    const response = await fetchWithTimeout(
      withWorkspaceScope(`/api/agent/tasks/count?${params.toString()}`, readActiveWorkspaceFromCookie()),
      { signal },
    );
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const payload = (await response.json()) as TaskCounts;
    if (!signal.aborted) setCounts(payload);
  }, [typeFilter]);

  const readList = useCallback(async (signal: AbortSignal): Promise<Shown> => {
    const params = new URLSearchParams({
      view: "row",
      limit: String(pageSize),
      offset: String(offset),
    });
    if (statusFilter) params.set("status", statusFilter);
    if (typeFilter) params.set("task_type", typeFilter);
    const response = await fetchWithTimeout(
      withWorkspaceScope(`/api/agent/tasks?${params.toString()}`, readActiveWorkspaceFromCookie()),
      { signal },
    );
    const json = (await response.json()) as TaskListResponse;
    if (!response.ok) throw new Error(JSON.stringify(json));
    const rows = json.tasks ?? [];
    return { rows, total: Math.max(rows.length, Number(json.total) || 0), offset, card: null, mark: json.mark };
  }, [offset, pageSize, statusFilter, typeFilter]);

  const readCard = useCallback(async (signal: AbortSignal): Promise<Shown> => {
    const taskPath = `/api/agent/tasks/${encodeURIComponent(taskIdFilter)}`;
    const [taskResult, logResult, eventsResult] = await Promise.allSettled([
      fetchWithTimeout(taskPath, { signal }),
      fetchWithTimeout(`${taskPath}/log`, { signal }),
      fetchWithTimeout(`/api/runtime/events?limit=${EVENTS_LIMIT}`, { signal }, EVENTS_TIMEOUT_MS),
    ]);
    if (taskResult.status === "rejected") throw taskResult.reason;
    if (!taskResult.value.ok && taskResult.value.status !== 404) throw new Error(`HTTP ${taskResult.value.status}`);
    const task = taskResult.value.ok ? ((await taskResult.value.json()) as AgentTask) : null;
    const log = logResult.status === "fulfilled" && logResult.value.ok
      ? String(((await logResult.value.json()) as TaskLogResponse).log || "")
      : "";
    // A task without a log answers 404: that one is complete.
    const logFailed = logResult.status === "rejected" || logResult.value.status >= 500;

    let events: RuntimeEvent[] = [];
    let eventsWarning: string | null = null;
    if (eventsResult.status === "rejected") {
      eventsWarning = String(eventsResult.reason || "runtime events unavailable");
    } else if (!eventsResult.value.ok) {
      eventsWarning = `HTTP ${eventsResult.value.status}`;
    } else {
      const payload = (await eventsResult.value.json()) as RuntimeEvent[] | { items?: RuntimeEvent[] };
      const recordedAt = (event: RuntimeEvent) => Date.parse(String(event.recorded_at || "")) || 0;
      events = (Array.isArray(payload) ? payload : payload.items ?? [])
        .filter((event) => String(asRecord(event.metadata).task_id || "").trim() === taskIdFilter)
        .sort((a, b) => recordedAt(b) - recordedAt(a));
    }

    // The few ideas this one card touches, by name. Without it their ids are shown.
    const taskIdeaId = task && taskIdea(task)?.ideaId;
    const ideaIds = new Set(
      [taskIdeaId, ...events.flatMap((event) => [event.idea_id, event.origin_idea_id])]
        .map((id) => String(id || "").trim())
        .filter(Boolean),
    );
    const names = await Promise.all(
      [...ideaIds].map(async (id) => {
        const response = await fetchWithTimeout(`/api/ideas/${encodeURIComponent(id)}`, { signal }).catch(() => null);
        const idea = response?.ok ? ((await response.json()) as { name?: string }) : null;
        return [id, String(idea?.name || "").trim()] as const;
      }),
    );
    const ideaNames = Object.fromEntries(names.filter(([, name]) => name));
    return {
      rows: task ? [{ ...task, idea_name: (taskIdeaId && ideaNames[taskIdeaId]) || null }] : [],
      total: task ? 1 : 0,
      offset: 0,
      card: { id: taskIdFilter, task, log, events, eventsWarning, ideaNames },
      incomplete: logFailed || eventsWarning !== null,
    };
  }, [taskIdFilter]);

  const loadRows = useCallback(async (signal: AbortSignal) => {
    setStatus((prev) => (prev === "ok" ? "ok" : "loading"));
    // What arrived is shown even when the rest failed; a load that throws is tried again.
    const [rows, countsRead] = await Promise.allSettled([
      (taskIdFilter ? readCard : readList)(signal),
      loadCounts(signal),
    ]);
    if (signal.aborted) return;
    if (rows.status === "rejected") {
      setStatus("error");
      setError(String(rows.reason));
      throw rows.reason;
    }
    shownRef.current = rows.value;
    setShown(rows.value);
    setStatus("ok");
    setError(null);
    if (countsRead.status === "rejected") throw countsRead.reason;
    if (rows.value.incomplete) throw new Error("a part of the card is missing");
    return rows.value.mark;
  }, [loadCounts, readCard, readList, taskIdFilter]);

  // A running task writes its log and evidence without a change to the task itself.
  const freshFor = useCallback(() => {
    const running = IN_PROGRESS.includes(shownRef.current.card?.task?.status ?? "");
    return running ? RUNNING_CARD_FRESH_FOR_MS : undefined;
  }, []);

  const loadActivity = useCallback(async (signal: AbortSignal) => {
    const [active, recent] = await Promise.all(
      ["/api/agent/tasks/active", "/api/agent/tasks/activity?limit=30&heartbeats=false"].map(async (path) => {
        const response = await fetchWithTimeout(path, { signal });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const payload = (await response.json()) as ActivityEvent[] | { items?: ActivityEvent[] };
        return Array.isArray(payload) ? payload : payload.items ?? [];
      }),
    );
    if (signal.aborted) return;
    setActiveTasks(active);
    setRecentActivity(recent);
  }, []);

  const reload = useLive("tasks", loadRows, freshFor);
  useLive("activity", loadActivity);

  // Between a card and the list, or two cards, nothing of the one left is shown as the other.
  const fits = (shown.card?.id ?? "") === taskIdFilter;
  const view = status === "ok" && !fits ? "loading" : status;
  const { rows, total: totalTasks, offset: shownOffset, card } = fits ? shown : NOTHING;
  const selectedTask = card?.task ?? null;
  const selectedTaskEvents = card?.events ?? NO_EVENTS;
  const ideaNamesById = card?.ideaNames ?? NO_NAMES;
  const pageStart = rows.length > 0 ? shownOffset + 1 : 0;
  const pageEnd = shownOffset + rows.length;
  const hasPrevious = page > 1;
  const hasNext = pageEnd < totalTasks;
  const pageHref = (to: number) => {
    const params = new URLSearchParams({ page: String(to), page_size: String(pageSize) });
    if (statusFilter) params.set("status", statusFilter);
    if (typeFilter) params.set("task_type", typeFilter);
    return `/tasks?${params.toString()}`;
  };

  const selectedContext = useMemo(() => asRecord(selectedTask?.context), [selectedTask]);
  const evidenceIdeas = useMemo(() => {
    const map = new Map<string, string>();
    const fromContext = String(selectedContext.idea_id || "").trim();
    if (fromContext) map.set(fromContext, "task context");
    for (const event of selectedTaskEvents) {
      const ideaId = String(event.idea_id || "").trim();
      const originIdeaId = String(event.origin_idea_id || "").trim();
      if (ideaId && !map.has(ideaId)) map.set(ideaId, "runtime idea_id");
      if (originIdeaId && !map.has(originIdeaId)) map.set(originIdeaId, "runtime origin_idea_id");
    }
    return [...map.entries()].map(([ideaId, source]) => ({
      ideaId,
      ideaName: ideaNamesById[ideaId] || undefined,
      source,
    }));
  }, [ideaNamesById, selectedContext, selectedTaskEvents]);
  const evidenceEvents = useMemo(() => {
    return selectedTaskEvents.map((event) => {
      const metadata = asRecord(event.metadata);
      return {
        id: event.id,
        recordedAt: event.recorded_at,
        endpoint: event.endpoint,
        statusCode: event.status_code,
        trackingKind: String(metadata.tracking_kind || "").trim(),
        finalStatus: String(metadata.task_final_status || "").trim(),
        reviewPassFail: String(metadata.review_pass_fail || "").trim(),
        verifiedAssertions: String(metadata.verified_assertions || "").trim(),
        infrastructureCostUsd: toNumber(metadata.infrastructure_cost_usd),
        externalProviderCostUsd: toNumber(metadata.external_provider_cost_usd),
        totalCostUsd: toNumber(metadata.total_cost_usd),
      };
    });
  }, [selectedTaskEvents]);

  const acceptanceProof = useMemo(() => {
    let infrastructureCostUsd = 0;
    let externalProviderCostUsd = 0;
    let totalCostUsd = 0;
    for (const row of evidenceEvents) {
      if (row.trackingKind !== "agent_tool_call") continue;
      infrastructureCostUsd += row.infrastructureCostUsd;
      externalProviderCostUsd += row.externalProviderCostUsd;
      totalCostUsd += row.totalCostUsd;
    }
    const completionRow = evidenceEvents.find((row) => row.trackingKind === "agent_task_completion");
    const reviewPassFail = completionRow?.reviewPassFail || "";
    const verifiedAssertions = completionRow?.verifiedAssertions || "";
    const reviewAccepted = reviewPassFail === "PASS" ? true : reviewPassFail === "FAIL" ? false : null;
    return {
      reviewPassFail,
      verifiedAssertions,
      reviewAccepted,
      infrastructureCostUsd: Number(infrastructureCostUsd.toFixed(6)),
      externalProviderCostUsd: Number(externalProviderCostUsd.toFixed(6)),
      totalCostUsd: Number(totalCostUsd.toFixed(6)),
    };
  }, [evidenceEvents]);

  const readyCount = countOf(counts, READY);
  const activeCount = countOf(counts, IN_PROGRESS);
  const blockedCount = countOf(counts, NEEDS_ATTENTION);
  const finishedCount = countOf(counts, ["completed"]);
  const selectedSummary = taskIdFilter
    ? selectedTask
      ? describeTaskStatus(selectedTask.status)
      : view === "loading"
        ? "Loading selected work card…"
        : "The selected work card is unavailable right now."
    : "Open a work card to see details and keep it up to date.";

  return (
    <main className="min-h-screen px-4 pb-8 pt-6 sm:px-6 lg:px-8">
      <div className="mx-auto w-full max-w-7xl space-y-4">
        <section className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 sm:p-7 space-y-3">
          <p className="text-sm text-muted-foreground">{t("tasks.workView")}</p>
          <h1 className="text-3xl md:text-4xl font-light tracking-tight">{t("tasks.title")}</h1>
          <LiveLost />
          <p className="max-w-3xl text-sm text-muted-foreground sm:text-base">
            {t("tasks.lede")}
          </p>
          <p className="text-xs text-muted-foreground">
            {statusFilter || typeFilter || taskIdFilter ? t("tasks.showingFiltered") : t("tasks.showingAll")}
          </p>
          <div className="flex flex-wrap gap-2">
            <Link href="/today" className="rounded-lg border border-border/30 px-3 py-1.5 text-sm text-muted-foreground hover:text-foreground hover:bg-accent/60 transition-all duration-200">
              {t("tasks.today")}
            </Link>
            <Link href="/ideas" className="rounded-lg border border-border/30 px-3 py-1.5 text-sm text-muted-foreground hover:text-foreground hover:bg-accent/60 transition-all duration-200">
              {t("nav.ideas")}
            </Link>
            <Link href="/flow" className="rounded-lg border border-border/30 px-3 py-1.5 text-sm text-muted-foreground hover:text-foreground hover:bg-accent/60 transition-all duration-200">
              {t("tasks.progress")}
            </Link>
            <Link href="/demo" className="rounded-lg border border-border/30 px-3 py-1.5 text-sm text-muted-foreground hover:text-foreground hover:bg-accent/60 transition-all duration-200">
              {t("tasks.demo")}
            </Link>
          </div>
        </section>

        <section className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3 lg:grid-cols-5">
          <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-1">
            <p className="text-muted-foreground">{t("tasks.statCards")}</p>
            <p className="text-2xl font-light text-primary">{rows.length}</p>
          </div>
          <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-1">
            <p className="text-muted-foreground">{t("tasks.statReady")}</p>
            <p className="text-2xl font-light text-primary">{readyCount}</p>
          </div>
          <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-1">
            <p className="text-muted-foreground">{t("tasks.statInProgress")}</p>
            <p className="text-2xl font-light text-primary">{activeCount}</p>
          </div>
          <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-1">
            <p className="text-muted-foreground">{t("tasks.statAttention")}</p>
            <p className="text-2xl font-light text-primary">{blockedCount}</p>
          </div>
          <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-1">
            <p className="text-muted-foreground">{t("tasks.statFinished")}</p>
            <p className="text-2xl font-light text-primary">{finishedCount}</p>
          </div>
        </section>

        {activeTasks.length > 0 && (
          <section className="rounded-2xl border border-amber-500/30 bg-gradient-to-b from-amber-500/5 to-card/30 p-5 space-y-3">
            <div className="flex items-center gap-2">
              <span className="relative flex h-2.5 w-2.5">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-amber-400/60" />
                <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-amber-400" />
              </span>
              <h2 className="text-lg font-medium">{t("tasks.activeNow")}</h2>
            </div>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {activeTasks.map((task) => (
                <Link
                  key={task.task_id}
                  href={`/tasks/${encodeURIComponent(task.task_id)}`}
                  className="rounded-xl border border-amber-500/20 bg-card/60 p-4 space-y-2 hover:border-amber-500/40 transition-all duration-200"
                >
                  <div className="flex items-start gap-2">
                    <span className="relative flex h-2 w-2 mt-1.5 shrink-0">
                      <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-amber-400/50" />
                      <span className="relative inline-flex h-2 w-2 rounded-full bg-amber-400" />
                    </span>
                    <div>
                      <span className="text-sm font-medium text-foreground line-clamp-1">
                        {(() => {
                          const ideaId = String(task.data?.idea_id || "");
                          const ideaName = String(task.data?.idea_name || "") || ideaId.replace(/-/g, " ");
                          const taskType = String(task.data?.task_type || task.event_type || "working");
                          return ideaName ? `${taskType}: ${ideaName}` : taskType;
                        })()}
                      </span>
                      <p className="text-xs text-muted-foreground mt-0.5">
                        {task.node_name || "node"} · {task.provider || "agent"} · <Elapsed since={task.timestamp} />
                      </p>
                    </div>
                  </div>
                </Link>
              ))}
            </div>
          </section>
        )}

        {recentActivity.length > 0 && !taskIdFilter && (
          <section className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-3">
            <h2 className="text-lg font-medium">{t("tasks.recentActivity")}</h2>
            <div className="space-y-1.5 max-h-48 overflow-y-auto">
              {recentActivity.map((event) => (
                <div key={event.id} className="flex items-center gap-2 text-xs text-muted-foreground">
                  <span className={`inline-flex h-1.5 w-1.5 rounded-full shrink-0 ${
                    event.event_type === "completed" ? "bg-green-400" :
                    event.event_type === "failed" || event.event_type === "timeout" ? "bg-red-400" :
                    event.event_type === "executing" ? "bg-amber-400" :
                    "bg-muted-foreground/40"
                  }`} />
                  <Link
                    href={`/tasks/${encodeURIComponent(event.task_id)}`}
                    className="hover:text-foreground transition-colors"
                  >
                    {(() => {
                      const ideaId = String(event.data?.idea_id || "");
                      const ideaName = String(event.data?.idea_name || "") || ideaId.replace(/-/g, " ");
                      const taskType = String(event.data?.task_type || "");
                      return ideaName
                        ? <span>{taskType ? `${taskType}: ` : ""}{ideaName}</span>
                        : <span className="font-mono">{event.task_id.slice(0, 8)}</span>;
                    })()}
                  </Link>
                  <span>{event.event_type}</span>
                  {event.node_name && <span>on {event.node_name}</span>}
                  {event.provider && <span>via {event.provider}</span>}
                  {typeof event.data?.duration_s === "number" && (
                    <span className="text-muted-foreground/70">
                      {event.data.duration_s < 60
                        ? `${Math.round(event.data.duration_s)}s`
                        : `${Math.floor(event.data.duration_s / 60)}m ${Math.round(event.data.duration_s % 60)}s`}
                    </span>
                  )}
                  <span className="ml-auto tabular-nums">{new Date(event.timestamp).toLocaleTimeString()}</span>
                </div>
              ))}
            </div>
          </section>
        )}

        {taskIdFilter ? (
          <section className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-2">
            <h2 className="text-xl font-medium">{t("tasks.selectedCard")}</h2>
            <p className="text-sm text-muted-foreground">{selectedSummary}</p>
          </section>
        ) : null}

        {view === "loading" && <p className="text-muted-foreground">{t("tasks.loadingCards")}</p>}
        {status === "error" && <p className="text-destructive">Error: {error}</p>}

        {view === "ok" && (
          <>
            <TasksListSection
              filteredRows={rows}
              pageStart={pageStart}
              pageEnd={pageEnd}
              totalTasks={totalTasks}
              page={page}
              statusFilter={statusFilter}
              typeFilter={typeFilter}
              taskIdFilter={taskIdFilter}
              hasPrevious={hasPrevious}
              hasNext={hasNext}
              previousHref={pageHref(Math.max(1, page - 1))}
              nextHref={pageHref(page + 1)}
            />

            {taskIdFilter ? (
              <EvidenceTrail
                taskIdFilter={taskIdFilter}
                selectedTask={selectedTask}
                selectedTaskLog={card?.log ?? ""}
                selectedTaskEventsWarning={card?.eventsWarning ?? null}
                selectedContext={selectedContext}
                evidenceIdeas={evidenceIdeas}
                evidenceEvents={evidenceEvents}
                acceptanceProof={acceptanceProof}
                onTaskUpdated={reload}
              />
            ) : null}
          </>
        )}
      </div>
    </main>
  );
}

function TasksLoadingFallback() {
  const t = useT();
  return (
    <main className="min-h-screen px-4 pb-8 pt-6 sm:px-6 lg:px-8">
      <div className="mx-auto w-full max-w-7xl">
        <p className="text-muted-foreground">{t("tasks.loadingCards")}</p>
      </div>
    </main>
  );
}

export default function TasksPage() {
  return (
    <Suspense fallback={<TasksLoadingFallback />}>
      <TasksPageContent />
    </Suspense>
  );
}
