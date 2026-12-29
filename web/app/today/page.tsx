import type { Metadata } from "next";
import Link from "next/link";

import TodayTopIdeaQuickLaunch from "@/components/today/TodayTopIdeaQuickLaunch";
import { getApiBase } from "@/lib/api";
import { fetchJsonOrNull } from "@/lib/fetch";
import { countOf, IN_PROGRESS, NEEDS_ATTENTION, READY, taskIdea, type TaskCounts } from "@/lib/tasks";
import { withWorkspaceScope } from "@/lib/workspace";
import { getActiveWorkspaceFromCookie } from "@/lib/workspace-server";
import {
  explainIdeaPriority,
  formatConfidence,
  formatCount,
  formatUsd,
  humanizeIdeaPriority,
  humanizeManifestationStatus,
  humanizeStatus,
} from "@/lib/humanize";

type Idea = {
  id: string;
  name: string;
  description: string;
  potential_value: number;
  actual_value: number;
  value_gap: number;
  confidence: number;
  manifestation_status: string;
  free_energy_score: number;
};

type IdeasResponse = {
  ideas: Idea[];
};

type Task = {
  id: string;
  status: string;
  task_type: string;
  direction: string;
  idea_id?: string | null;
  idea_name?: string | null;
  context?: Record<string, unknown> | null;
};

export const metadata: Metadata = {
  title: "Today",
  description: "One-page view for the best next work, what needs attention, and how to keep progress moving.",
};

export const dynamic = "force-dynamic";

const SHOWN_TASKS = 6;

function shortText(value: string, maxLen = 140): string {
  const normalized = value.trim();
  if (normalized.length <= maxLen) return normalized;
  return `${normalized.slice(0, maxLen - 1)}...`;
}

function workTypeLabel(taskType: string): string {
  if (taskType === "impl") return "Build step";
  if (taskType === "review") return "Check-in";
  if (taskType === "spec") return "Plan";
  return "Work card";
}

function proofLabel(status: string): string {
  return humanizeManifestationStatus(status);
}

export default async function TodayPrioritiesPage() {
  const apiBase = getApiBase();
  const workspaceId = await getActiveWorkspaceFromCookie();
  const newest = async (status: string) => {
    const path = withWorkspaceScope(`${apiBase}/api/agent/tasks?view=row&status=${status}&limit=${SHOWN_TASKS}`, workspaceId);
    return (await fetchJsonOrNull<{ tasks?: Task[] }>(path, { cache: "no-store" }, 5000))?.tasks ?? [];
  };
  const [ideasPayload, counts, ...tasksByUrgency] = await Promise.all([
    fetchJsonOrNull<IdeasResponse>(withWorkspaceScope(`${apiBase}/api/ideas`, workspaceId), { cache: "no-store" }, 5000),
    fetchJsonOrNull<TaskCounts>(withWorkspaceScope(`${apiBase}/api/agent/tasks/count`, workspaceId), { cache: "no-store" }, 5000),
    ...["failed", "needs_decision", "running", "pending"].map(newest),
  ]);

  const ideas = ideasPayload?.ideas || [];
  const topIdeas = [...ideas].sort((a, b) => b.free_energy_score - a.free_energy_score).slice(0, 4);

  const [failed, undecided, running, ready] = tasksByUrgency;
  const blockedTask = failed[0] ?? undecided[0];
  const activeTask = running[0] ?? ready[0];
  const tasksToReview = [failed, undecided, running, ready].flat().slice(0, SHOWN_TASKS);

  const topIdea = topIdeas[0] || null;
  const mainNextAction = blockedTask
    ? {
        title: "Unblock the most stuck work",
        detail: shortText(blockedTask.direction, 180),
        href: `/tasks?task_id=${encodeURIComponent(blockedTask.id)}`,
        cta: "Open stuck work",
      }
    : activeTask
      ? {
          title: "Check the work that is already moving",
          detail: shortText(activeTask.direction, 180),
          href: `/tasks?task_id=${encodeURIComponent(activeTask.id)}`,
          cta: "Open current work",
        }
      : topIdea
        ? {
            title: "Turn the best idea into the next piece of work",
            detail: shortText(topIdea.description, 180),
            href: `/ideas/${encodeURIComponent(topIdea.id)}`,
            cta: "Open top idea",
          }
        : {
            title: "No priorities yet",
            detail: "Seed demo data or create an idea to start planning today's work.",
            href: "/demo",
            cta: "Open demo path",
          };

  return (
    <main className="min-h-screen px-4 md:px-8 py-10 max-w-6xl mx-auto space-y-8">
      {/* Hero */}
      <section className="space-y-3">
        <p className="text-sm text-muted-foreground">Your one-page work view</p>
        <h1 className="text-3xl md:text-4xl font-light tracking-tight">
          What To Focus On Today
        </h1>
        <p className="max-w-3xl text-muted-foreground leading-relaxed">
          One screen for the best next work, what is blocked, and where to go to keep momentum.
        </p>
      </section>

      {/* Stats */}
      <section className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-1">
          <p className="text-sm text-muted-foreground">Ideas to consider</p>
          <p className="text-2xl font-light text-primary">{formatCount(topIdeas.length)}</p>
        </div>
        <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-1">
          <p className="text-sm text-muted-foreground">Work in progress</p>
          <p className="text-2xl font-light text-primary">{countOf(counts, [...READY, ...IN_PROGRESS])}</p>
          <p className="text-xs text-muted-foreground">
            {countOf(counts, IN_PROGRESS)} running, {countOf(counts, READY)} ready to start
          </p>
        </div>
        <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-1">
          <p className="text-sm text-muted-foreground">Needs attention</p>
          <p className="text-2xl font-light text-primary">{countOf(counts, NEEDS_ATTENTION)}</p>
          <p className="text-xs text-muted-foreground">
            {countOf(counts, ["needs_decision"])} wait for a decision, {countOf(counts, ["failed"])} failed
          </p>
        </div>
        <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-1">
          <p className="text-sm text-muted-foreground">Best upside today</p>
          <p className="text-2xl font-light text-primary">{formatUsd(topIdea?.value_gap || 0)}</p>
        </div>
      </section>

      {/* Best Next Move */}
      <section className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-6 md:p-8 space-y-3">
        <h2 className="text-xl font-medium">Best Next Move</h2>
        <p className="font-medium text-foreground/90">{mainNextAction.title}</p>
        <p className="text-sm text-muted-foreground leading-relaxed">{mainNextAction.detail}</p>
        <Link
          href={mainNextAction.href}
          className="inline-block text-sm text-primary hover:text-foreground transition-colors duration-300"
        >
          {mainNextAction.cta} &rarr;
        </Link>
      </section>

      {topIdea ? (
        <TodayTopIdeaQuickLaunch ideaId={topIdea.id} ideaName={topIdea.name} />
      ) : null}

      {/* Two-column: Ideas + Tasks */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <article className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-6 space-y-4">
          <h2 className="text-xl font-medium">Best Places To Make Progress</h2>
          {topIdeas.length === 0 ? (
            <p className="text-sm text-muted-foreground">No ideas available yet. Once the API is running, top ideas will appear here.</p>
          ) : (
            <div className="space-y-3">
              {topIdeas.map((idea) => (
                <div key={idea.id} className="rounded-xl border border-border/20 bg-background/40 p-4 space-y-2">
                  <Link
                    href={`/ideas/${encodeURIComponent(idea.id)}`}
                    className="font-medium hover:text-primary transition-colors duration-300"
                    title={`Idea ID: ${idea.id}`}
                  >
                    {idea.name}
                  </Link>
                  <p className="text-sm text-muted-foreground leading-relaxed">{shortText(idea.description, 140)}</p>
                  <div className="flex items-center gap-3">
                    <div className="flex-1 h-1.5 rounded-full bg-muted/40 overflow-hidden">
                      <div
                        className="h-full rounded-full bg-primary/60"
                        style={{ width: `${Math.min(idea.confidence * 100, 100)}%` }}
                      />
                    </div>
                    <span className="text-xs text-muted-foreground whitespace-nowrap">
                      {formatConfidence(idea.confidence)}
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {humanizeIdeaPriority(idea.free_energy_score)} &middot; {proofLabel(idea.manifestation_status)} &middot; {formatUsd(idea.value_gap)} available
                  </p>
                  <div className="flex flex-wrap gap-4 text-sm">
                    <Link
                      href={`/ideas/${encodeURIComponent(idea.id)}`}
                      className="text-primary hover:text-foreground transition-colors duration-300"
                      title={`Idea ID: ${idea.id}`}
                    >
                      Open idea &rarr;
                    </Link>
                    <Link
                      href={`/flow?idea_id=${encodeURIComponent(idea.id)}`}
                      className="text-muted-foreground hover:text-foreground transition-colors duration-300"
                      title={`Idea ID: ${idea.id}`}
                    >
                      View progress
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          )}
        </article>

        <article className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-6 space-y-4">
          <h2 className="text-xl font-medium">Work That Needs Attention</h2>
          {tasksToReview.length === 0 ? (
            <p className="text-sm text-muted-foreground">No tasks available yet. Work cards appear here when tasks are created.</p>
          ) : (
            <div className="space-y-3">
              {tasksToReview.map((task) => {
                const idea = taskIdea(task);
                return (
                <div key={task.id} className="rounded-xl border border-border/20 bg-background/40 p-4 space-y-2">
                  <Link
                    href={`/tasks?task_id=${encodeURIComponent(task.id)}`}
                    className="font-medium hover:text-primary transition-colors duration-300"
                    title={`Task ID: ${task.id}`}
                  >
                    {humanizeStatus(task.status)} {workTypeLabel(task.task_type)}
                  </Link>
                  <p className="text-sm text-muted-foreground leading-relaxed">{shortText(task.direction, 140)}</p>
                  <p className="text-xs text-muted-foreground">
                    Idea: {idea ? idea.ideaName || "Linked idea" : "No linked idea yet"}
                    {idea ? (
                      <>
                        {" "}&middot;{" "}
                        <Link
                          href={`/ideas/${encodeURIComponent(idea.ideaId)}`}
                          className="text-primary hover:text-foreground transition-colors duration-300"
                          title={`Idea ID: ${idea.ideaId}`}
                        >
                          Open idea
                        </Link>
                      </>
                    ) : null}
                  </p>
                </div>
                );
              })}
            </div>
          )}
        </article>
      </section>
    </main>
  );
}
