import type { Metadata } from "next";
import Link from "next/link";
import { cookies } from "next/headers";

import { EditablePageIntro } from "@/components/content/EditablePageContent";
import { getApiBase } from "@/lib/api";
import IdeasListView from "@/components/ideas/IdeasListView";
import { withWorkspaceScope } from "@/lib/workspace";
import { getActiveWorkspaceFromCookie } from "@/lib/workspace-server";
import { createTranslator } from "@/lib/i18n";
import { DEFAULT_LOCALE, isSupportedLocale, type LocaleCode } from "@/lib/locales";
import type { IdeaWithScore } from "@/lib/types";

export const metadata: Metadata = {
  title: "Ideas",
  description: "Browse ideas in plain language and choose what looks most worth moving next.",
};

type IdeasResponse = {
  ideas: IdeaWithScore[];
};

const PILLAR_ORDER = [
  "realization",
  "pipeline",
  "economics",
  "surfaces",
  "network",
  "foundation",
] as const;

type PillarName = (typeof PILLAR_ORDER)[number];

const PILLAR_KEY: Record<PillarName, string> = {
  realization: "ideas.pillarRealization",
  pipeline: "ideas.pillarPipeline",
  economics: "ideas.pillarEconomics",
  surfaces: "ideas.pillarSurfaces",
  network: "ideas.pillarNetwork",
  foundation: "ideas.pillarFoundation",
};

async function loadIdeas(curatedOnly: boolean, workspaceId: string, lang: LocaleCode): Promise<IdeasResponse> {
  const API = getApiBase();
  const langParam = lang === DEFAULT_LOCALE ? "" : `&lang=${lang}`;
  const qs = curatedOnly ? `?curated_only=true&limit=50${langParam}` : `?limit=500${langParam}`;
  const url = withWorkspaceScope(`${API}/api/ideas${qs}`, workspaceId);
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return (await res.json()) as IdeasResponse;
}

function groupByPillar(ideas: IdeaWithScore[]): Record<string, IdeaWithScore[]> {
  const groups: Record<string, IdeaWithScore[]> = {};
  for (const p of PILLAR_ORDER) groups[p] = [];
  const unknown: IdeaWithScore[] = [];
  for (const i of ideas) {
    const p = (i.pillar ?? "").toLowerCase();
    if (p && p in groups) groups[p].push(i);
    else unknown.push(i);
  }
  if (unknown.length) groups["_unknown"] = unknown;
  for (const k of Object.keys(groups)) {
    groups[k].sort((a, b) => b.free_energy_score - a.free_energy_score);
  }
  return groups;
}

function getRootIdeas(allIdeas: IdeaWithScore[]): IdeaWithScore[] {
  const byId = new Map(allIdeas.map((i) => [i.id, i]));
  return allIdeas
    .filter((i) => {
      if (!i.parent_idea_id) return true;
      return !byId.has(i.parent_idea_id);
    })
    .sort((a, b) => b.free_energy_score - a.free_energy_score);
}

type SearchParams = { all?: string };

export default async function IdeasPage({
  searchParams,
}: {
  searchParams?: Promise<SearchParams>;
}) {
  const params = (await searchParams) ?? {};
  const showAll = params.all === "1" || params.all === "true";
  const workspaceId = await getActiveWorkspaceFromCookie();
  const cookieStore = await cookies();
  const cookieLang = cookieStore.get("NEXT_LOCALE")?.value;
  const lang: LocaleCode = isSupportedLocale(cookieLang) ? cookieLang : DEFAULT_LOCALE;
  const t = createTranslator(lang);
  const data = await loadIdeas(!showAll, workspaceId, lang);

  const allIdeas = data.ideas;
  const roots = getRootIdeas([...allIdeas]);
  const grouped = !showAll ? groupByPillar(allIdeas) : null;

  return (
    <main className="min-h-screen px-4 sm:px-6 lg:px-8 py-8 max-w-5xl mx-auto space-y-8">
      <EditablePageIntro
        pageId="ideas"
        sourcePage="/ideas"
        title={t("ideas.title")}
        description={t("ideas.lede")}
      />

      <section className="space-y-4" aria-labelledby="ideas-list-heading">
        <div className="space-y-2">
          <h2 id="ideas-list-heading" className="text-xl font-semibold tracking-tight">
            {showAll ? t("ideas.sectionAll") : t("ideas.sectionPortfolio")}
          </h2>
          <p className="text-sm text-muted-foreground max-w-2xl leading-relaxed">
            {showAll ? t("ideas.sectionAllLede") : t("ideas.sectionPortfolioLede")}
          </p>
        </div>
        {allIdeas.length === 0 ? (
          <div className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-8 text-center space-y-3">
            <p className="text-lg text-muted-foreground">{t("ideas.empty")}</p>
            <Link
              href="/ideas/new"
              className="inline-block text-primary hover:text-foreground transition-colors underline underline-offset-4"
            >
              {t("ideas.shareArrow")}
            </Link>
          </div>
        ) : showAll ? (
          <IdeasListView ideas={roots} />
        ) : grouped ? (
          <div className="space-y-8">
            {PILLAR_ORDER.map((pillar) => {
              const bucket = grouped[pillar] ?? [];
              if (bucket.length === 0) return null;
              return (
                <div key={pillar} className="space-y-3">
                  <h3 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground/90 border-b border-border/30 pb-2">
                    {t(PILLAR_KEY[pillar])}
                  </h3>
                  <IdeasListView ideas={bucket} />
                </div>
              );
            })}
            {grouped["_unknown"] && grouped["_unknown"].length > 0 && (
              <div className="space-y-3">
                <h3 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground/90 border-b border-border/30 pb-2">
                  {t("ideas.other")}
                </h3>
                <IdeasListView ideas={grouped["_unknown"]} />
              </div>
            )}
          </div>
        ) : null}
        <div className="pt-2">
          <Link
            href={showAll ? "/ideas" : "/ideas?all=1"}
            className="text-xs text-muted-foreground hover:text-foreground transition-colors underline underline-offset-4"
          >
            {showAll ? t("ideas.toggleShowCurated") : t("ideas.toggleShowAll")}
          </Link>
        </div>
      </section>

      {/* Bottom nudge */}
      <section className="py-8 text-center border-t border-border/20">
        <p className="text-muted-foreground mb-3">{t("ideas.haveIdea")}</p>
        <Link
          href="/ideas/new"
          className="text-primary hover:text-foreground transition-colors duration-300 underline underline-offset-4"
        >
          {t("ideas.shareIt")}
        </Link>
      </section>

      {/* Where to go next */}
      <nav className="py-8 text-center space-y-2 border-t border-border/20" aria-label={t("ideas.whereNext")}>
        <p className="text-xs text-muted-foreground/80 uppercase tracking-wider">{t("ideas.whereNext")}</p>
        <div className="flex flex-wrap justify-center gap-4 text-sm">
          <Link href="/resonance" className="text-amber-600 dark:text-amber-400 hover:underline">{t("nav.resonance")}</Link>
          <Link href="/concepts" className="text-amber-600 dark:text-amber-400 hover:underline">{t("nav.sub.concepts")}</Link>
          <Link href="/news" className="text-amber-600 dark:text-amber-400 hover:underline">{t("nav.news")}</Link>
        </div>
      </nav>
    </main>
  );
}
