import type { Metadata } from "next";
import Link from "next/link";

import { getApiBase } from "@/lib/api";

export const metadata: Metadata = {
  title: "News",
  description:
    "News from sources we chose for what they lift up, newest first.",
};

type NewsItem = {
  title: string;
  description: string;
  url: string;
  published_at: string | null;
  source: string;
};

type NewsFeedResponse = {
  count: number;
  items: NewsItem[];
};

function formatDate(iso: string | null): string {
  if (!iso) return "Unknown date";
  try {
    return new Date(iso).toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  } catch {
    return iso;
  }
}

async function loadNewsFeed(): Promise<NewsItem[]> {
  try {
    const API = getApiBase();
    const res = await fetch(`${API}/api/news/feed?limit=30`, {
      cache: "no-store",
    });
    if (!res.ok) return [];
    const data = (await res.json()) as NewsFeedResponse;
    return Array.isArray(data.items) ? data.items : [];
  } catch {
    return [];
  }
}

export default async function NewsPage() {
  const newsItems = await loadNewsFeed();

  return (
    <main className="min-h-screen px-4 sm:px-6 lg:px-8 py-8 max-w-5xl mx-auto space-y-8">
      <header className="space-y-2">
        <h1 className="text-3xl font-bold tracking-tight">News</h1>
        <p className="max-w-3xl text-muted-foreground leading-relaxed">
          News from sources we chose because they write about what people
          repair, grow and learn from one another. Newest first, each linked
          to where it was written.
        </p>
      </header>

      {/* News feed */}
      <section className="rounded-2xl border border-border/30 bg-gradient-to-b from-card/60 to-card/30 p-5 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-medium">Latest News</h2>
          <span className="text-xs text-muted-foreground">
            {newsItems.length} items
          </span>
        </div>

        {newsItems.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No news right now. Look in again a little later.
          </p>
        ) : (
          <ul className="space-y-3 text-sm">
            {newsItems.map((item, idx) => (
              <li
                key={`${item.title}-${idx}`}
                className="rounded-xl border border-border/20 bg-background/40 p-4 space-y-1.5"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium bg-muted text-muted-foreground">
                    {item.source}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {formatDate(item.published_at)}
                  </span>
                </div>
                <h3 className="font-medium">
                  {item.url ? (
                    <a
                      href={item.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="hover:text-blue-400 transition-colors"
                    >
                      {item.title}
                    </a>
                  ) : (
                    item.title
                  )}
                </h3>
                {item.description ? (
                  <p className="text-muted-foreground line-clamp-2">
                    {item.description}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Navigation */}
      <nav
        className="py-8 text-center space-y-2 border-t border-border/20"
        aria-label="Related pages"
      >
        <p className="text-xs text-muted-foreground/80 uppercase tracking-wider">
          Explore more
        </p>
        <div className="flex flex-wrap justify-center gap-4 text-sm">
          <Link href="/ideas" className="text-blue-400 hover:underline">
            Ideas
          </Link>
          <Link href="/resonance" className="text-emerald-400 hover:underline">
            Resonance
          </Link>
        </div>
      </nav>
    </main>
  );
}
