/** What was changed on a node of the graph, newest first, and the way back to an earlier state. */

import { getApiBase } from "@/lib/api";

export type NodeChange = {
  number: number;
  /** ISO time, or "" when it was not kept. */
  when: string;
  /** The contributor's name, or "" when nobody knows. */
  who: string;
  /** What changed, with how it stood before: a text, or "" for what is no plain text. */
  fields: { name: string; before: string }[];
  /** Whether the state before is known, so it can come back. */
  canReturn: boolean;
};

/** One change as `GET /api/graph/nodes/{id}/revisions` tells it. */
type Revision = {
  revision_number: number;
  captured_at?: string | null;
  author?: string | null;
  fields_changed?: string[] | null;
  snapshot?: Record<string, unknown> | null;
};

const revisionsOf = (nodeId: string) =>
  `${getApiBase()}/api/graph/nodes/${encodeURIComponent(nodeId)}/revisions`;

function changeOf(revision: Revision): NodeChange {
  const before = revision.snapshot ?? {};
  const properties = (before.properties ?? {}) as Record<string, unknown>;
  return {
    number: revision.revision_number,
    when: revision.captured_at ?? "",
    canReturn: revision.snapshot != null,
    who: (revision.author ?? "").replace(/^contributor:/, ""),
    fields: (revision.fields_changed ?? []).map((field) => {
      const name = field.replace(/^properties\./, "");
      const value = before[name] ?? properties[name];
      return {
        name: name.replaceAll("_", " "),
        before: typeof value === "string" || typeof value === "number" ? String(value) : "",
      };
    }),
  };
}

/** The changes of a node, or null when they could not be read. */
export async function readHistory(nodeId: string): Promise<NodeChange[] | null> {
  try {
    const res = await fetch(revisionsOf(nodeId), { cache: "no-store" });
    if (!res.ok) return null;
    const told: Revision[] | { items?: Revision[] } = await res.json();
    return (Array.isArray(told) ? told : told.items ?? []).map(changeOf);
  } catch {
    return null;
  }
}

/** Bring back the state a change replaced. It is a change like any other, in the name of who asks. */
export function bringBack(nodeId: string, number: number): Promise<Response> {
  return fetch(`${revisionsOf(nodeId)}/${number}/restore`, { method: "POST", headers: { "X-Edit-Source": "web" } });
}
