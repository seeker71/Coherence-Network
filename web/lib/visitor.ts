import { getApiBase } from "@/lib/api";

/**
 * Fetch how many things this visitor has touched — contributions,
 * inspired-by links, gatherings. Used by the MeButton door to
 * show "step in · N held open", turning the invitation into a
 * mirror of what the visitor has already done.
 */
export async function countVisitorFootprint(contributorId: string): Promise<number> {
  if (!contributorId) return 0;
  try {
    const res = await fetch(
      `${getApiBase()}/api/edges?from_id=${encodeURIComponent(contributorId)}&limit=50`,
      { cache: "no-store" },
    );
    if (!res.ok) return 0;
    const body: { items?: unknown[] } = await res.json();
    return Array.isArray(body.items) ? body.items.length : 0;
  } catch {
    return 0;
  }
}
