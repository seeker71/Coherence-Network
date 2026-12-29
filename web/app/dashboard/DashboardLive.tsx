"use client";

import Link from "next/link";

import { isHere, readCounts, readNodes, readRunning } from "@/app/pipeline/data";
import { NodesSection } from "@/app/pipeline/NodesSection";
import { PartState, Stat } from "@/app/pipeline/parts";
import { RunningSection } from "@/app/pipeline/RunningSection";
import { LiveLost } from "@/components/LiveLost";
import { useT } from "@/components/MessagesProvider";
import { useLiveData } from "@/lib/live";
import { countOf, IN_PROGRESS, READY } from "@/lib/tasks";

import { readPulse } from "./data";
import { DevicesSection } from "./DevicesSection";
import { DecisionsSection, HoldUpSection, IdeasSection, PhasesSection } from "./PulseSections";
import { TaskLog } from "./TaskLog";

const LINKS = [
  ["/pipeline", "dashboard.toPipeline"],
  ["/tasks", "nav.workCards"],
  ["/ideas", "nav.ideas"],
];

export function DashboardLive() {
  const t = useT();
  const pulse = useLiveData("tasks", readPulse);
  const counts = useLiveData("tasks", readCounts);
  const nodes = useLiveData("nodes", readNodes);
  const running = useLiveData("activity", readRunning);
  return (
    <>
      <header className="space-y-3">
        <h1 className="text-3xl font-light tracking-tight md:text-4xl">{t("dashboard.title")}</h1>
        <p className="max-w-2xl text-muted-foreground">{t("dashboard.lede")}</p>
        <nav className="flex flex-wrap gap-2">
          {LINKS.map(([href, label]) => (
            <Link key={href} href={href} className="rounded-lg border border-border/30 px-3 py-1.5 text-sm text-muted-foreground transition-all duration-200 hover:bg-accent/60 hover:text-foreground">
              {t(label)}
            </Link>
          ))}
        </nav>
      </header>
      <LiveLost />
      <HoldUpSection pulse={pulse} />
      <section>
        <PartState of={counts} />
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label={t("pipeline.statNodesOnline")} value={nodes.data ? `${nodes.data.filter(isHere).length} / ${nodes.data.length}` : "–"} />
          <Stat label={t("pipeline.statTasksExecuting")} value={countOf(counts.data, IN_PROGRESS)} />
          <Stat label={t("pipeline.statTasksPending")} value={countOf(counts.data, READY)} />
          <Stat label={t("dashboard.undecidedShort")} value={countOf(counts.data, ["needs_decision"])} />
        </div>
      </section>
      <RunningSection running={running} counts={counts.data} />
      <TaskLog running={running} />
      {pulse.data && (
        <>
          <PhasesSection pulse={pulse.data} />
          <DecisionsSection pulse={pulse.data} />
        </>
      )}
      <div className="grid gap-5 lg:grid-cols-2">
        <NodesSection nodes={nodes} />
        <div className="space-y-5">
          {pulse.data && <IdeasSection pulse={pulse.data} />}
          <DevicesSection />
        </div>
      </div>
    </>
  );
}
