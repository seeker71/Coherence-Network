import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { getApiBase } from "@/lib/api";
import { buildFlowSearchParams } from "@/lib/egress";
import {
  explainIdeaPriority,
  formatConfidence,
  humanizeIdeaPriority,
  humanizeManifestationStatus,
} from "@/lib/humanize";
import { inlineMarkdownToHtml } from "@/lib/vision-utils";
import IdeaShare from "@/components/idea_share";
import IdeaLensPanel from "@/components/ideas/IdeaLensPanel";
import IdeaDetailTabs from "@/components/ideas/IdeaDetailTabs";
import { NodeHistory } from "@/components/presence/NodeHistory";
import { ReactionBar } from "@/components/ReactionBar";
import { loadPublicWebConfig } from "@/lib/app-config";
import type { IdeaWithScore } from "@/lib/types";
import { IdeaReadPing } from "./IdeaReadPing";

const { fetchDefaults: FETCH_DEFAULTS, webUiBaseUrl: BASE_URL } = loadPublicWebConfig();
const FETCH_TIMEOUT_MS = FETCH_DEFAULTS.timeoutMs;
const FETCH_RETRY_DELAY_MS = 250;
const FETCH_RETRY_ATTEMPTS = FETCH_DEFAULTS.retryAttempts;
export const revalidate = 90;

export async function generateMetadata({
  params,
}: {
  params: Promise<{ idea_id: string }>;
}): Promise<Metadata> {
  const resolved = await params;
  const ideaId = decodeURIComponent(resolved.idea_id);
  const result = await loadIdea(ideaId);
  if (result.kind !== "ok") {
    return { title: "Idea" };
  }
  const idea = result.idea;
  const ideaUrl = `${BASE_URL}/ideas/${encodeURIComponent(idea.id)}`;
  return {
    title: idea.name,
    description: idea.description.slice(0, 300),
    openGraph: {
      title: idea.name,
      description: idea.description.slice(0, 300),
      url: ideaUrl,
      type: "article",
    },
    twitter: {
      card: "summary",
      title: idea.name,
      description: idea.description.slice(0, 200),
    },
  };
}

type FlowItem = {
  idea_id: string;
  contributors: {
    all: string[];
    by_role: Record<string, string[]>;
  };
};

type FlowResponse = {
  items: FlowItem[];
};

type LoadIdeaResult =
  | { kind: "ok"; idea: IdeaWithScore }
  | { kind: "not_found" }
  | { kind: "error"; details: string };

function IdeaContentMarkdown({ content }: { content?: string | null }) {
  const blocks = (content || "").split(/\n{2,}/).map((block) => block.trim()).filter(Boolean);
  if (blocks.length === 0) return null;

  return (
    <section className="max-w-3xl rounded-xl border border-border/30 bg-card/40 p-5 text-sm text-muted-foreground leading-relaxed space-y-4">
      {blocks.map((block, index) => {
        if (block.startsWith("# ") && !block.startsWith("## ")) return null;
        if (block.startsWith("## ") || block.startsWith("### ")) {
          const isH3 = block.startsWith("### ");
          const lines = block.split("\n");
          const heading = lines[0].slice(isH3 ? 4 : 3).trim();
          const rest = lines.slice(1).join("\n").trim();
          return (
            <div key={`${heading}-${index}`} className="space-y-2">
              {isH3 ? (
                <h3 className="text-base font-medium text-foreground">{heading}</h3>
              ) : (
                <h2 className="text-xl font-semibold text-foreground">{heading}</h2>
              )}
              {rest && (
                <p dangerouslySetInnerHTML={{ __html: inlineMarkdownToHtml(rest) }} />
              )}
            </div>
          );
        }
        if (block.startsWith("- ")) {
          const items = block
            .split("\n")
            .map((line) => line.trim())
            .filter((line) => line.startsWith("- "));
          return (
            <ul key={`list-${index}`} className="space-y-2 pl-5">
              {items.map((item, itemIndex) => (
                <li
                  key={`${index}-${itemIndex}`}
                  className="list-disc"
                  dangerouslySetInnerHTML={{ __html: inlineMarkdownToHtml(item.slice(2).trim()) }}
                />
              ))}
            </ul>
          );
        }
        return (
          <p
            key={`p-${index}`}
            dangerouslySetInnerHTML={{ __html: inlineMarkdownToHtml(block) }}
          />
        );
      })}
    </section>
  );
}

type ActivityEvent = {
  type: string;
  timestamp: string;
  summary: string;
  contributor_id?: string | null;
};

type LoadFlowResult = {
  flow: FlowItem | null;
  details: string | null;
};

type IdeaListPayload =
  | {
      ideas?: IdeaWithScore[];
    }
  | IdeaWithScore[];

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchJsonWithRetries<T>(
  url: string,
  attempts = FETCH_RETRY_ATTEMPTS,
): Promise<{ status: number | null; data: T | null; details: string | null }> {
  let lastStatus: number | null = null;
  let lastDetails: string | null = null;

  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    const controller = new AbortController();
    const timeoutId = setTimeout(
      () => controller.abort(new DOMException("Request timed out", "TimeoutError")),
      FETCH_TIMEOUT_MS,
    );
    try {
      const res = await fetch(url, { cache: "no-store", signal: controller.signal });
      lastStatus = res.status;
      if (res.ok) {
        return { status: res.status, data: (await res.json()) as T, details: null };
      }
      lastDetails = `HTTP ${res.status}`;
      if (res.status < 500 && res.status !== 429) {
        return { status: res.status, data: null, details: lastDetails };
      }
    } catch (error) {
      lastDetails = String(error);
    } finally {
      clearTimeout(timeoutId);
    }
    if (attempt < attempts) {
      await wait(FETCH_RETRY_DELAY_MS * attempt);
    }
  }

  return { status: lastStatus, data: null, details: lastDetails };
}

async function loadIdea(ideaId: string): Promise<LoadIdeaResult> {
  const API = getApiBase();
  const detailUrl = `${API}/api/ideas/${encodeURIComponent(ideaId)}`;
  const detailResult = await fetchJsonWithRetries<IdeaWithScore>(detailUrl);
  if (detailResult.data) return { kind: "ok", idea: detailResult.data };
  if (detailResult.status === 404) return { kind: "not_found" };

  // Fallback to idea list lookup when detail route is intermittently unavailable.
  const listUrl = `${API}/api/ideas?limit=60`;
  const listResult = await fetchJsonWithRetries<IdeaListPayload>(listUrl);
  const listPayload = listResult.data;
  const ideaRows = Array.isArray(listPayload)
    ? listPayload
    : Array.isArray(listPayload?.ideas)
      ? listPayload.ideas
      : [];
  const fromList = ideaRows.find((idea) => idea.id === ideaId);
  if (fromList) return { kind: "ok", idea: fromList };

  const detailReason = detailResult.details || "detail endpoint unavailable";
  const listReason = listResult.details || "ideas fallback unavailable";
  return { kind: "error", details: `${detailReason}; fallback ${listReason}` };
}

async function loadFlowForIdea(ideaId: string): Promise<LoadFlowResult> {
  const API = getApiBase();
  const params = buildFlowSearchParams({ ideaId });
  const url = `${API}/api/inventory/flow?${params.toString()}`;
  const result = await fetchJsonWithRetries<FlowResponse>(url);
  if (!result.data || !Array.isArray(result.data.items)) {
    return { flow: null, details: result.details || "Flow payload unavailable" };
  }
  return {
    flow: result.data.items.find((item) => item.idea_id === ideaId) ?? null,
    details: null,
  };
}

async function loadIdeaActivity(ideaId: string): Promise<ActivityEvent[]> {
  try {
    const API = getApiBase();
    const res = await fetch(`${API}/api/ideas/${encodeURIComponent(ideaId)}/activity?limit=20`, {
      cache: "no-store",
    });
    if (!res.ok) return [];
    const data = await res.json();
    return Array.isArray(data) ? data : data.events ?? [];
  } catch {
    return [];
  }
}

type ChildIdea = {
  id: string;
  name: string;
  description: string;
  manifestation_status: string;
  free_energy_score: number;
};

async function loadChildIdeas(ideaId: string): Promise<ChildIdea[]> {
  try {
    const API = getApiBase();
    const res = await fetch(`${API}/api/ideas/${encodeURIComponent(ideaId)}/children`, { cache: "no-store" });
    if (!res.ok) return [];
    const data = await res.json();
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

export default async function IdeaDetailPage({ params }: { params: Promise<{ idea_id: string }> }) {
  const resolved = await params;
  const ideaId = decodeURIComponent(resolved.idea_id);
  const ideaResult = await loadIdea(ideaId);
  if (ideaResult.kind === "not_found") {
    notFound();
  }
  if (ideaResult.kind === "error") {
    return (
      <main className="min-h-screen px-4 sm:px-6 lg:px-8 py-8 max-w-4xl mx-auto space-y-8">
        <h1 className="text-3xl font-bold tracking-tight">Idea Details Unavailable</h1>
        <p className="text-muted-foreground">
          Could not load this idea from upstream right now.
        </p>
        <p className="text-sm text-muted-foreground">
          details <code>{ideaResult.details}</code>
        </p>
        <div className="flex flex-wrap gap-3 text-sm">
          <Link href="/ideas" className="underline hover:text-foreground">
            Back to ideas
          </Link>
        </div>
      </main>
    );
  }

  const idea = ideaResult.idea;
  const [flowResult, activity, childIdeas] = await Promise.all([
    loadFlowForIdea(ideaId),
    loadIdeaActivity(ideaId),
    loadChildIdeas(ideaId),
  ]);
  const flow = flowResult.flow;

  return (
    <main className="min-h-screen px-4 sm:px-6 lg:px-8 py-8 max-w-5xl mx-auto space-y-6">
      <IdeaReadPing ideaId={idea.id} />

      {/* Breadcrumb */}
      <div className="flex flex-wrap gap-3 text-sm">
        <Link href="/ideas" className="text-amber-600 dark:text-amber-400 hover:underline">
          Ideas
        </Link>
        <span className="text-muted-foreground/40">/</span>
        <span className="text-muted-foreground">{idea.name}</span>
      </div>

      {/* Header */}
      <div className="space-y-2">
        <div className="flex items-baseline justify-between gap-3">
          <h1 className="text-3xl font-bold tracking-tight">{idea.name}</h1>
          <Link
            href={`/ideas/${encodeURIComponent(idea.id)}/edit`}
            className="text-sm text-stone-500 hover:text-amber-300/80 transition-colors"
          >
            Edit
          </Link>
        </div>
        <p className="max-w-3xl text-muted-foreground">{idea.description}</p>
        <IdeaContentMarkdown content={idea.content_markdown} />
        <p className="text-sm text-muted-foreground">
          Current proof level: {humanizeManifestationStatus(idea.manifestation_status)}
        </p>
        <IdeaShare
          ideaId={idea.id}
          name={idea.name}
          description={idea.description}
          status={humanizeManifestationStatus(idea.manifestation_status)}
          url={`${BASE_URL}/ideas/${encodeURIComponent(idea.id)}`}
        />
      </div>

      {/* Tabbed content */}
      <IdeaDetailTabs
        idea={idea}
        flow={flow}
        activity={activity}
        display={{
          manifestationLabel: humanizeManifestationStatus(idea.manifestation_status),
          priorityLabel: humanizeIdeaPriority(idea.free_energy_score),
          priorityExplain: explainIdeaPriority(idea.free_energy_score),
          confidence: formatConfidence(idea.confidence),
        }}
        childIdeas={childIdeas}
      >
        {/* Interactive server-rendered client component placed in the Overview tab */}
        <IdeaLensPanel ideaId={idea.id} defaultLens="libertarian" />

      </IdeaDetailTabs>

      <NodeHistory nodeId={idea.id} />

      {/* Where to go next */}
      <nav className="py-8 text-center space-y-2 border-t border-border/20" aria-label="Where to go next">
        <p className="text-xs text-muted-foreground/80 uppercase tracking-wider">Where to go next</p>
        <div className="flex flex-wrap justify-center gap-4 text-sm">
          <Link href="/ideas" className="text-amber-600 dark:text-amber-400 hover:underline">All Ideas</Link>
          <Link href="/resonance" className="text-amber-600 dark:text-amber-400 hover:underline">Resonance</Link>
          <Link href="/ideas/new" className="text-amber-600 dark:text-amber-400 hover:underline">Share an idea</Link>
        </div>
      </nav>

      <section className="max-w-3xl mx-auto px-4 pb-10">
        <ReactionBar entityType="idea" entityId={idea.id} />
      </section>
    </main>
  );
}
