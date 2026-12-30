"use client";

import Link from "next/link";
import { useState } from "react";
import { useExpertMode } from "@/components/expert-mode-context";
import { ClientTabs } from "@/components/ui/client-tabs";
import type { IdeaQuestion, IdeaWithScore } from "@/lib/types";

type FlowItem = {
  idea_id: string;
  contributors: {
    all: string[];
    by_role: Record<string, string[]>;
  };
};

type ActivityEvent = {
  type: string;
  timestamp: string;
  summary: string;
  contributor_id?: string | null;
};

type ChildIdea = {
  id: string;
  name: string;
  description: string;
  manifestation_status: string;
  free_energy_score: number;
};

interface IdeaDetailTabsProps {
  idea: IdeaWithScore;
  flow: FlowItem | null;
  activity: ActivityEvent[];
  /** Preformatted display values */
  display: {
    manifestationLabel: string;
    priorityLabel: string;
    priorityExplain: string;
    confidence: string;
  };
  /** Child ideas whose parent_idea_id equals this idea (absorbed under the super-idea). */
  childIdeas?: ChildIdea[];
  /** Child slot: the interactive IdeaLensPanel */
  children?: React.ReactNode;
}

function activityIcon(type: string): string {
  if (type === "change_request") return "📝";
  if (type === "question_answered") return "💡";
  if (type === "question_added") return "❓";
  if (type === "stage_advanced") return "🚀";
  if (type === "value_recorded") return "📊";
  if (type === "lineage_link") return "🔗";
  return "•";
}

function timeAgo(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  const hours = Math.floor(diff / 3600000);
  if (hours < 1) return "just now";
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

export default function IdeaDetailTabs({
  idea,
  flow,
  activity,
  display,
  childIdeas,
  children,
}: IdeaDetailTabsProps) {
  const { isExpert } = useExpertMode();
  const [rawJsonOpen, setRawJsonOpen] = useState(false);

  const contributorCount = flow?.contributors.all.length ?? 0;

  const childCount = childIdeas?.length ?? 0;

  const tabs = [
    { id: "overview", label: "Overview" },
    ...(childCount > 0 ? [{ id: "absorbed", label: "Absorbed", count: childCount }] : []),
    { id: "contributors", label: "Contributors", count: contributorCount },
    { id: "history", label: "History", count: activity.length },
  ];

  return (
    <ClientTabs tabs={tabs} defaultTab="overview">
      {(activeTab) => (
        <>
          {activeTab === "overview" && (
            <div className="space-y-6">
              {/* Metrics grid */}
              <section className="grid grid-cols-2 md:grid-cols-3 gap-4 text-sm">
                <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5">
                  <p className="text-muted-foreground text-xs">
                    {isExpert ? "Manifestation status" : "How real it is"}
                  </p>
                  <p className="text-lg font-semibold mt-1">{display.manifestationLabel}</p>
                  {isExpert && (
                    <p className="text-xs text-muted-foreground mt-1 font-mono">{idea.manifestation_status}</p>
                  )}
                </div>
                <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5">
                  <p className="text-muted-foreground text-xs">
                    {isExpert ? "Free energy score" : "Best time to work on this"}
                  </p>
                  <p className="text-lg font-semibold mt-1">{display.priorityLabel}</p>
                  <p className="text-xs text-muted-foreground mt-1">{display.priorityExplain}</p>
                  {isExpert && (
                    <p className="text-xs text-muted-foreground font-mono">{idea.free_energy_score.toFixed(4)}</p>
                  )}
                </div>
                <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5">
                  <p className="text-muted-foreground text-xs">
                    {isExpert ? "Confidence score" : "How sure we are"}
                  </p>
                  <p className="text-lg font-semibold mt-1">{display.confidence}</p>
                  {isExpert && (
                    <p className="text-xs text-muted-foreground font-mono">{idea.confidence.toFixed(4)}</p>
                  )}
                </div>
              </section>

              {/* Interactive children (lens panel) */}
              {children}

              {/* Open questions */}
              <section className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-6 space-y-3">
                <h2 className="text-lg font-semibold">
                  {isExpert ? "Open questions" : "Questions still to answer"}
                </h2>
                {idea.open_questions.length === 0 && (
                  <p className="text-sm text-muted-foreground">Nothing open right now.</p>
                )}
                <ul className="space-y-2 text-sm">
                  {idea.open_questions.map((q) => (
                    <li key={q.question} className="rounded-xl border border-border/20 bg-background/40 p-4 space-y-1">
                      <p className="font-medium">{q.question}</p>
                      {!isExpert ? (
                        <p className="text-muted-foreground">
                          {q.answer ? `Current answer: ${q.answer}` : "No answer yet."}
                        </p>
                      ) : (
                        <>
                          <p className="text-muted-foreground">
                            Value to whole: {q.value_to_whole} | Estimated cost: {q.estimated_cost}
                          </p>
                          {q.answer ? (
                            <p className="text-muted-foreground">Answer: {q.answer}</p>
                          ) : (
                            <p className="text-muted-foreground">No answer yet.</p>
                          )}
                          {q.measured_delta != null && (
                            <p className="text-xs font-mono text-muted-foreground">
                              Measured delta: {q.measured_delta}
                            </p>
                          )}
                        </>
                      )}
                    </li>
                  ))}
                </ul>
              </section>

              {/* Expert: raw JSON toggle */}
              {isExpert && (
                <section className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-6 space-y-3 text-sm">
                  <div className="flex items-center justify-between">
                    <h2 className="text-lg font-semibold">Raw JSON</h2>
                    <button
                      type="button"
                      onClick={() => setRawJsonOpen((v) => !v)}
                      className="rounded-md border border-border px-3 py-1.5 text-xs hover:bg-muted/60"
                    >
                      {rawJsonOpen ? "Hide" : "Show"}
                    </button>
                  </div>
                  {rawJsonOpen && (
                    <pre className="overflow-x-auto rounded-xl bg-muted/30 p-4 text-xs font-mono whitespace-pre-wrap">
                      {JSON.stringify(idea, null, 2)}
                    </pre>
                  )}
                </section>
              )}
            </div>
          )}

          {activeTab === "absorbed" && childIdeas && (
            <div className="space-y-4 text-sm">
              <h2 className="text-lg font-semibold">
                {isExpert ? "Child ideas (parent_idea_id match)" : "Ideas absorbed into this one"}
              </h2>
              <p className="text-muted-foreground text-xs">
                These ideas were wired under this super-idea during the fractal restructure.
              </p>
              {childIdeas.length === 0 ? (
                <p className="text-muted-foreground">No absorbed ideas yet.</p>
              ) : (
                <ul className="space-y-2">
                  {childIdeas.map((c) => (
                    <li key={c.id} className="rounded-xl border border-border/20 bg-background/40 p-4 space-y-1">
                      <Link
                        href={`/ideas/${encodeURIComponent(c.id)}`}
                        className="underline hover:text-foreground font-medium"
                      >
                        {c.name}
                      </Link>
                      {c.description && (
                        <p className="text-xs text-muted-foreground leading-relaxed line-clamp-2">
                          {c.description}
                        </p>
                      )}
                      {isExpert && (
                        <p className="text-xs font-mono text-muted-foreground">
                          {c.id} · fes={c.free_energy_score.toFixed(3)}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {activeTab === "contributors" && (
            <div className="space-y-4 text-sm">
              <h2 className="text-lg font-semibold">
                {isExpert ? "Contributors" : "People who worked on this"}
              </h2>
              {!flow ? (
                <p className="text-muted-foreground">Contributor data not available.</p>
              ) : (
                <>
                  <p className="text-muted-foreground">
                    {contributorCount} {contributorCount === 1 ? "person" : "people"} touched this idea.
                  </p>
                  {flow.contributors.all.length > 0 && (
                    <ul className="space-y-2">
                      {flow.contributors.all.map((cId) => (
                        <li key={cId} className="rounded-xl border border-border/20 bg-background/40 p-4 flex items-center justify-between">
                          <Link href={`/people/${encodeURIComponent(cId)}`} className="underline hover:text-foreground">{cId}</Link>
                          {isExpert && (
                            <span className="text-xs font-mono text-muted-foreground">
                              {Object.entries(flow.contributors.by_role)
                                .filter(([, ids]) => ids.includes(cId))
                                .map(([role]) => role)
                                .join(", ") || "contributor"}
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                  <Link href="/people" className="text-primary hover:underline">
                    Open people view &rarr;
                  </Link>
                </>
              )}
            </div>
          )}

          {activeTab === "history" && (
            <div className="space-y-4 text-sm">
              <h2 className="text-lg font-semibold">
                {isExpert ? "Activity events" : "Recent activity"}
              </h2>
              {activity.length === 0 ? (
                <p className="text-muted-foreground">No activity recorded yet.</p>
              ) : (
                <div className="relative space-y-0">
                  {activity.map((event, i) => (
                    <div key={i} className="relative flex gap-3 pb-4 last:pb-0">
                      <div className="flex flex-col items-center">
                        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-muted/60 text-xs">
                          {activityIcon(event.type)}
                        </span>
                        {i < activity.length - 1 && (
                          <div className="mt-1 w-px flex-1 bg-border/40" />
                        )}
                      </div>
                      <div className="min-w-0 flex-1 pt-0.5">
                        <p className="text-foreground">{event.summary}</p>
                        <div className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
                          <span>{timeAgo(event.timestamp)}</span>
                          {event.contributor_id && (
                            <>
                              <span>&middot;</span>
                              <span>{event.contributor_id}</span>
                            </>
                          )}
                          {isExpert && (
                            <>
                              <span>&middot;</span>
                              <span className="font-mono">{event.type}</span>
                              <span className="font-mono">{event.timestamp}</span>
                            </>
                          )}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </ClientTabs>
  );
}
