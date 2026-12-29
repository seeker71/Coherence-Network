"use client";

import Link from "next/link";

import { EditablePageIntro } from "@/components/content/EditablePageContent";
import { LiveLost } from "@/components/LiveLost";
import { useT } from "@/components/MessagesProvider";
import { useAgo } from "@/lib/ago";
import { useLiveData } from "@/lib/live";
import { changedOf, countOf, IN_PROGRESS, lastOf, NOT_FINISHED, READY } from "@/lib/tasks";

import { ActivitySection } from "./ActivitySection";
import { isHere, readActivity, readCounts, readNodes, readProviders, readRunning } from "./data";
import { NodesSection } from "./NodesSection";
import { PANEL, PartState } from "./parts";
import { ProvidersSection } from "./ProvidersSection";
import { RunningSection } from "./RunningSection";

const LINKS = [
  ["/tasks", "nav.workCards"],
  ["/nodes", "nav.nodes"],
  ["/ideas", "nav.ideas"],
  ["/flow", "pipeline.progress"],
];

function Stat({ label, value, note }: { label: string; value: React.ReactNode; note?: string }) {
  return (
    <div className={`${PANEL} space-y-1 p-4`}>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-2xl font-light tabular-nums text-foreground">{value}</p>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </div>
  );
}

export default function PipelinePage() {
  const t = useT();
  const ago = useAgo();
  const nodes = useLiveData("nodes", readNodes);
  const counts = useLiveData("tasks", readCounts);
  const running = useLiveData("activity", readRunning);
  const activity = useLiveData("activity", readActivity);
  const providers = useLiveData("tasks", readProviders);

  const lately = (statuses: string[]) => {
    const last = lastOf(counts.data, statuses);
    return last ? t("pipeline.statLast", { time: ago(last) }) : undefined;
  };

  return (
    <main className="min-h-screen px-4 pb-8 pt-6 sm:px-6 lg:px-8">
      <div className="mx-auto w-full max-w-7xl space-y-5">
        <section className={`${PANEL} space-y-3 p-5 sm:p-7`}>
          <EditablePageIntro
            pageId="pipeline"
            sourcePage="/pipeline"
            eyebrow={t("pipeline.liveView")}
            title={t("pipeline.title")}
            description={t("pipeline.liveLede")}
            className="space-y-1"
            eyebrowClassName="text-sm text-muted-foreground"
            titleClassName="text-3xl md:text-4xl font-light tracking-tight"
            descriptionClassName="max-w-2xl text-sm text-muted-foreground sm:text-base"
          />
          <div className="flex flex-wrap gap-2">
            {LINKS.map(([href, label]) => (
              <Link key={href} href={href} className="rounded-lg border border-border/30 px-3 py-1.5 text-sm text-muted-foreground transition-all duration-200 hover:bg-accent/60 hover:text-foreground">
                {t(label)}
              </Link>
            ))}
          </div>
        </section>

        <LiveLost />

        <section>
          <PartState of={counts} />
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            <Stat
              label={t("pipeline.statNodesOnline")}
              value={nodes.data ? `${nodes.data.filter(isHere).length} / ${nodes.data.length}` : "–"}
            />
            <Stat label={t("pipeline.statTasksExecuting")} value={countOf(counts.data, IN_PROGRESS)} />
            <Stat label={t("pipeline.statTasksPending")} value={countOf(counts.data, READY)} />
            <Stat
              label={t("pipeline.statCompletedDay")}
              value={changedOf(counts.data, ["completed"])}
              note={lately(["completed"])}
            />
            <Stat
              label={t("pipeline.statFailedDay")}
              value={changedOf(counts.data, NOT_FINISHED)}
              note={lately(NOT_FINISHED)}
            />
          </div>
        </section>

        <RunningSection running={running} counts={counts.data} />

        <div className="grid gap-5 lg:grid-cols-2">
          <NodesSection nodes={nodes} />
          <ProvidersSection stats={providers} />
        </div>

        <ActivitySection activity={activity} />
      </div>
    </main>
  );
}
