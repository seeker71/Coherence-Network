"use client";

import Link from "next/link";

import { useT } from "@/components/MessagesProvider";
import { useAgo } from "@/lib/ago";
import type { LiveData } from "@/lib/live";

import { isHere, type NetworkNode } from "./data";
import { PANEL, PartState } from "./parts";

function rateColor(rate: number): string {
  if (rate >= 0.8) return "text-emerald-700 dark:text-emerald-400";
  if (rate >= 0.5) return "text-yellow-700 dark:text-yellow-400";
  return "text-red-700 dark:text-red-400";
}

function loadColor(percent: number, busy: number, full: number): string {
  if (percent > full) return "text-red-700 dark:text-red-400";
  if (percent > busy) return "text-yellow-700 dark:text-yellow-400";
  return "text-foreground";
}

function Meter({ label, percent, busy, full }: { label: string; percent?: number; busy: number; full: number }) {
  if (percent === undefined) return null;
  return (
    <div className="rounded-lg bg-card/40 px-2.5 py-1.5">
      <p className="text-muted-foreground">{label}</p>
      <p className={`font-medium ${loadColor(percent, busy, full)}`}>{percent}%</p>
    </div>
  );
}

function NodeCard({ node, ago }: { node: NetworkNode; ago: ReturnType<typeof useAgo> }) {
  const t = useT();
  const { system_metrics: metrics, git } = node.capabilities ?? {};
  const rate = node.streak?.success_rate ?? null;
  const dot = node.status === "online" ? "bg-emerald-400" : "bg-yellow-400";

  return (
    <li className={`${PANEL} space-y-3 p-4`}>
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <span aria-hidden className={`h-2.5 w-2.5 shrink-0 rounded-full ${dot}`} />
          <div className="min-w-0">
            <p className="truncate text-sm font-medium text-foreground">{node.hostname}</p>
            <p className="text-xs text-muted-foreground">
              {node.status === "online" ? t("pipeline.online") : node.status} · {node.os_type} · {ago(node.last_seen_at)}
            </p>
          </div>
        </div>
        <div className="shrink-0 text-right">
          {rate === null ? (
            <p className="text-xs text-muted-foreground">{t("pipeline.noResults")}</p>
          ) : (
            <>
              <p className={`text-sm font-medium ${rateColor(rate)}`}>{Math.round(rate * 100)}%</p>
              <p className="text-xs text-muted-foreground">{t("pipeline.nTasks", { n: node.streak?.total_resolved ?? 0 })}</p>
            </>
          )}
        </div>
      </div>

      {metrics && (
        <div className="grid grid-cols-2 gap-2 text-xs">
          <Meter label="CPU" percent={metrics.cpu_percent} busy={60} full={80} />
          <Meter label="RAM" percent={metrics.memory_percent} busy={70} full={90} />
        </div>
      )}

      {node.providers.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {node.providers.slice(0, 4).map((provider) => (
            <span key={provider} className="rounded-md border border-border/30 bg-card/60 px-1.5 py-0.5 text-xs text-muted-foreground">
              {provider}
            </span>
          ))}
          {node.providers.length > 4 && (
            <span className="text-xs text-muted-foreground">+{node.providers.length - 4}</span>
          )}
        </div>
      )}

      {git && (
        <p className="font-mono text-xs text-muted-foreground">
          {git.local_sha} · {git.branch} · {t(git.up_to_date === "yes" ? "pipeline.upToDate" : "pipeline.behind")}
        </p>
      )}
    </li>
  );
}

export function NodesSection({ nodes }: { nodes: LiveData<NetworkNode[]> }) {
  const t = useT();
  const ago = useAgo();
  const here = nodes.data?.filter(isHere) ?? [];
  const silent = nodes.data?.filter((node) => !isHere(node)) ?? [];

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-medium">{t("pipeline.nodes")}</h2>
        <Link href="/nodes" className="text-xs text-muted-foreground transition-colors hover:text-foreground">
          {t("common.seeAll")}
        </Link>
      </div>
      <PartState of={nodes} loading={t("pipeline.loadingNodes")} />
      {nodes.data && here.length === 0 && (
        <p className={`${PANEL} p-6 text-center text-sm text-muted-foreground`}>
          {nodes.data.length === 0 ? t("pipeline.noNodes") : t("pipeline.noNodesOnline")}
        </p>
      )}
      <ul className="space-y-3">
        {here.map((node) => (
          <NodeCard key={node.node_id} node={node} ago={ago} />
        ))}
      </ul>
      {silent.length > 0 && (
        <details className={`${PANEL} p-4 text-sm`}>
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
            {t("pipeline.silentNodes", { n: silent.length })}
          </summary>
          <ul className="mt-3 space-y-1.5 text-xs text-muted-foreground">
            {silent.map((node) => (
              <li key={node.node_id} className="flex justify-between gap-3">
                <span className="min-w-0 truncate">
                  {node.hostname} · {node.os_type}
                </span>
                <span className="shrink-0">{ago(node.last_seen_at)}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
