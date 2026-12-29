"use client";

import { useT } from "@/components/MessagesProvider";
import type { LiveData } from "@/lib/live";

import type { ProviderStats } from "./data";
import { PANEL, PartState } from "./parts";

const RUNS_SHOWN = 5;

function healthColor(rate: number, blocked: boolean): string {
  if (blocked || rate < 0.4) return "text-red-700 dark:text-red-400";
  if (rate < 0.7) return "text-yellow-700 dark:text-yellow-400";
  return "text-emerald-700 dark:text-emerald-400";
}

function ProviderRow({ name, stats }: { name: string; stats: ProviderStats["providers"][string] }) {
  const t = useT();
  const runs = Array.from({ length: RUNS_SHOWN }, (_, i) => stats.last_5_runs[i]);
  return (
    <li className="flex items-center gap-3 border-b border-border/20 py-2 last:border-0">
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-foreground">{name.replace("claude/claude-", "claude/")}</p>
        <p className="text-xs text-muted-foreground">
          {t("pipeline.runsAverage", { n: stats.total_runs, s: Math.round(stats.avg_duration_s) })}
        </p>
      </div>
      <div className="flex gap-0.5">
        {runs.map((run, i) => {
          const word = t(!run ? "pipeline.runNone" : run.success ? "pipeline.runOk" : "pipeline.runFailed");
          const color = !run ? "bg-muted/30" : run.success ? "bg-emerald-400/70" : "bg-red-400/70";
          return <span key={i} role="img" aria-label={word} title={word} className={`h-3 w-3 rounded-sm ${color}`} />;
        })}
      </div>
      <div className="min-w-16 shrink-0 text-right">
        <p className={`text-sm font-medium tabular-nums ${healthColor(stats.last_5_rate, stats.blocked)}`}>
          {stats.blocked ? t("pipeline.blocked") : `${Math.round(stats.last_5_rate * 100)}%`}
        </p>
        <p className="whitespace-nowrap text-xs text-muted-foreground">{t("pipeline.chosen", { p: Math.round(stats.selection_probability * 100) })}</p>
      </div>
    </li>
  );
}

export function ProvidersSection({ stats }: { stats: LiveData<ProviderStats> }) {
  const t = useT();
  const { providers, summary, alerts } = stats.data ?? { providers: {}, summary: null, alerts: [] };
  const rows = Object.entries(providers);
  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-medium">{t("pipeline.providerHealth")}</h2>
        {summary && summary.total_providers > 0 && (
          <span className="text-xs text-muted-foreground">
            {t("pipeline.healthy", { n: summary.healthy_providers, all: summary.total_providers })}
          </span>
        )}
      </div>
      {alerts.length > 0 && (
        <div className="space-y-1 rounded-xl border border-red-500/30 bg-red-500/5 px-4 py-3">
          {alerts.map((alert) => (
            <p key={alert.provider + alert.metric} className="text-xs text-red-700 dark:text-red-300">
              ⚠ {alert.metric === "last_5_rate" ? t("pipeline.lowRate", { provider: alert.provider, p: Math.round(alert.value * 100) }) : alert.message}
            </p>
          ))}
        </div>
      )}
      <div className={`${PANEL} px-4 py-2`}>
        <PartState of={stats} loading={t("pipeline.loadingProvider")} />
        <ul>
          {rows.map(([name, row]) => (
            <ProviderRow key={name} name={name} stats={row} />
          ))}
        </ul>
        {stats.data && rows.length === 0 && (
          <p className="py-4 text-center text-sm text-muted-foreground">{t("pipeline.noProvider")}</p>
        )}
      </div>
    </section>
  );
}
