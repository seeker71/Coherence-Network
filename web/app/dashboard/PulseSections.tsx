"use client";

import Link from "next/link";

import { PANEL, PartState } from "@/app/pipeline/parts";
import { useT } from "@/components/MessagesProvider";
import { useAgo } from "@/lib/ago";
import type { LiveData } from "@/lib/live";

import type { IdeaAtWork, Phase, Pulse } from "./data";

const DECISIONS_SHOWN = 5;
const IDEAS_SHOWN = 5;
/** Kinds of task there are words for; another shows its own name. */
const KNOWN = ["spec", "impl", "test", "review", "code-review", "merge", "deploy", "verify", "reflect", "heal"];

function usePhaseName() {
  const t = useT();
  return (phase: string) => (KNOWN.includes(phase) ? t(`dashboard.phase.${phase}`) : phase);
}

const sum = (pulse: Pulse, what: "pending" | "needs_decision") =>
  Object.values(pulse.phase_stats).reduce((all, phase) => all + phase[what], 0);

const idle = (pulse: Pulse) =>
  Object.values(pulse.phase_stats).every((p) => p.completed + p.failed + p.pending + p.running + p.needs_decision === 0);

/** What keeps work from moving, or that nothing does. */
export function HoldUpSection({ pulse }: { pulse: LiveData<Pulse> }) {
  const t = useT();
  const phaseName = usePhaseName();
  const words = (now: Pulse): [title: string, more: string, href?: string, link?: string] => {
    const { type, phase } = now.bottleneck;
    const days = now.window_days;
    if (type === "stalled") return [t("dashboard.stalled"), t("dashboard.stalledMore", { n: sum(now, "pending"), days }), "/nodes", t("nav.nodes")];
    if (type === "decisions_waiting") return [t("dashboard.undecided"), t("dashboard.undecidedMore", { n: now.needs_decision_count }), "/tasks?status=needs_decision", t("dashboard.toDecisions")];
    if (type === "phase_failing" && phase) {
      const p = Math.round((now.phase_stats[phase]?.success_rate ?? 0) * 100);
      return [t("dashboard.failing", { phase: phaseName(phase) }), t("dashboard.failingMore", { p, days }), "/tasks?status=failed", t("dashboard.toFailed")];
    }
    if (idle(now)) return [t("dashboard.idle"), t("dashboard.idleMore"), "/propose", t("dashboard.toPropose")];
    if (type === "spec_starvation") return [t("dashboard.unplanned"), t("dashboard.unplannedMore", { n: now.ideas.without_spec, all: now.ideas.total_in_portfolio }), "/ideas", t("nav.ideas")];
    return [t("dashboard.flowing"), t("dashboard.flowingMore")];
  };
  const [title, more, href, link] = pulse.data ? words(pulse.data) : [null, null];
  return (
    <section className={`${PANEL} space-y-1 p-5`}>
      <h2 className="text-sm text-muted-foreground">{t("dashboard.holdUp")}</h2>
      <PartState of={pulse} loading={t("common.loading")} />
      {title && (
        <>
          <p className="text-xl font-light">{title}</p>
          <p className="max-w-2xl text-sm text-muted-foreground">
            {more}{" "}
            {href && (
              <Link href={href} className="text-foreground underline underline-offset-4 hover:no-underline">
                {link}
              </Link>
            )}
          </p>
        </>
      )}
    </section>
  );
}

function PhaseRow({ name, phase }: { name: string; phase: Phase }) {
  const t = useT();
  const ago = useAgo();
  const finished = phase.completed + phase.failed;
  const share = finished ? Math.round((phase.completed / finished) * 100) : 0;
  return (
    <tr className="border-t border-border/20">
      <th scope="row" className="py-2 pr-3 text-left font-normal">{name}</th>
      <td className="px-3 text-right tabular-nums">{phase.pending}</td>
      <td className="px-3 text-right tabular-nums">{phase.running}</td>
      <td className="px-3 text-right tabular-nums">{phase.needs_decision}</td>
      <td className="min-w-36 px-3">
        {finished ? (
          <div className="flex items-center gap-2">
            <span aria-hidden className="h-1.5 w-24 shrink-0 overflow-hidden rounded-full bg-red-500/40">
              <span className="block h-full bg-emerald-500" style={{ width: `${share}%` }} />
            </span>
            <span className="shrink-0 tabular-nums">{t("dashboard.okOf", { n: phase.completed, all: finished })}</span>
          </div>
        ) : (
          <span className="text-muted-foreground">{t("dashboard.none")}</span>
        )}
      </td>
      <td className="whitespace-nowrap pl-3 text-right text-muted-foreground">
        {phase.last_finished ? ago(phase.last_finished) : "–"}
      </td>
    </tr>
  );
}

export function PhasesSection({ pulse }: { pulse: Pulse }) {
  const t = useT();
  const phaseName = usePhaseName();
  const heads = [t("dashboard.waiting"), t("dashboard.running"), t("dashboard.undecidedShort")];
  return (
    <section className={`${PANEL} space-y-3 p-5`}>
      <h2 className="text-lg font-medium">{t("dashboard.phases")}</h2>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={t("dashboard.phases")}>
        <table className="w-full text-sm">
          <thead className="text-xs text-muted-foreground">
            <tr>
              <th scope="col" className="pb-2 pr-3 text-left font-normal">{t("dashboard.kind")}</th>
              {heads.map((head) => (
                <th key={head} scope="col" className="px-3 pb-2 text-right font-normal">{head}</th>
              ))}
              <th scope="col" className="px-3 pb-2 text-left font-normal">{t("dashboard.finishedIn", { days: pulse.window_days })}</th>
              <th scope="col" className="pb-2 pl-3 text-right font-normal">{t("dashboard.lastFinished")}</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(pulse.phase_stats).map(([phase, stats]) => (
              <PhaseRow key={phase} name={phaseName(phase)} phase={stats} />
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function DecisionsSection({ pulse }: { pulse: Pulse }) {
  const t = useT();
  const ago = useAgo();
  const phaseName = usePhaseName();
  if (pulse.needs_decision_count === 0) return null;
  return (
    <section className={`${PANEL} space-y-3 p-5`}>
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-lg font-medium">{t("dashboard.decisions", { n: pulse.needs_decision_count })}</h2>
        <Link href="/tasks?status=needs_decision" className="shrink-0 text-xs text-muted-foreground hover:text-foreground">
          {t("common.seeAll")}
        </Link>
      </div>
      <ul className="space-y-3">
        {pulse.needs_decision.slice(0, DECISIONS_SHOWN).map((task) => (
          <li key={task.task_id} className="text-sm">
            <Link href={`/tasks/${encodeURIComponent(task.task_id)}`} className="block space-y-0.5 hover:underline">
              <span className="flex justify-between gap-3">
                <span className="min-w-0 truncate">{[phaseName(task.task_type), task.idea_name].filter(Boolean).join(": ")}</span>
                <span className="shrink-0 text-xs text-muted-foreground">{ago(task.updated_at)}</span>
              </span>
              <span className="line-clamp-2 text-xs text-muted-foreground">{task.decision_prompt}</span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function IdeaList({ title, ideas, count }: { title: string; ideas: IdeaAtWork[]; count: number }) {
  const phaseName = usePhaseName();
  if (count === 0) return null;
  const phases = (idea: IdeaAtWork) => [
    ...(idea.completed_phases ?? []).map((phase) => `${phaseName(phase)} ✓`),
    ...(idea.failed_phases ?? []).map((phase) => `${phaseName(phase)} ✗`),
  ];
  return (
    <div className="space-y-2">
      <h3 className="text-sm text-muted-foreground">{title} ({count})</h3>
      <ul className="space-y-1.5 text-sm">
        {ideas.slice(0, IDEAS_SHOWN).map((idea) => (
          <li key={idea.idea_id} className="flex justify-between gap-3">
            <Link href={`/ideas/${encodeURIComponent(idea.idea_id)}`} className="min-w-0 truncate hover:underline">
              {idea.idea_name}
            </Link>
            <span className="shrink-0 text-xs text-muted-foreground">{phases(idea).join(" · ")}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function IdeasSection({ pulse }: { pulse: Pulse }) {
  const t = useT();
  const { ideas, window_days: days } = pulse;
  return (
    <section className={`${PANEL} space-y-3 p-5`}>
      <h2 className="text-lg font-medium">{t("dashboard.ideas", { days })}</h2>
      {ideas.advancing_count + ideas.stuck_count === 0 && (
        <p className="text-sm text-muted-foreground">
          {t("dashboard.noIdeas", { all: ideas.total_in_portfolio })}{" "}
          <Link href="/ideas" className="text-foreground underline underline-offset-4 hover:no-underline">{t("nav.ideas")}</Link>
        </p>
      )}
      {ideas.full_cycle_count > 0 && <p className="text-sm">{t("dashboard.fullCycle", { n: ideas.full_cycle_count })}</p>}
      <IdeaList title={t("dashboard.advancing")} ideas={ideas.advancing} count={ideas.advancing_count} />
      <IdeaList title={t("dashboard.stuck")} ideas={ideas.stuck} count={ideas.stuck_count} />
    </section>
  );
}
