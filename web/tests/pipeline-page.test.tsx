import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { NodesSection } from "@/app/pipeline/NodesSection";
import { RunningSection } from "@/app/pipeline/RunningSection";
import type { ActivityEvent, NetworkNode } from "@/app/pipeline/data";

vi.mock("@/components/MessagesProvider", () => {
  const t = (key: string, vars?: Record<string, unknown>) => [key, ...Object.values(vars ?? {})].join(" ");
  return { useT: () => t, useLocale: () => "en" };
});

const now = new Date().toISOString();
const read = <T,>(data: T | null, failed = false) => ({ data, at: data ? Date.now() : null, failed });
const counts = (running: number) => ({
  total: 9,
  by_status: { running, completed: 5 },
  last_changed: { completed: now },
});
const task = { id: "e", task_id: "t1", node_name: "here", provider: "p", event_type: "progress", data: {}, timestamp: now };

describe("what runs right now", () => {
  const says = (tasks: ActivityEvent[] | null, known: ReturnType<typeof counts> | null, failed = false) =>
    renderToStaticMarkup(createElement(RunningSection, { running: read(tasks, failed), counts: known }));

  it("says that nothing runs only when the tasks say so too", () => {
    expect(says([], counts(0))).toContain("pipeline.nothingRunning");
    expect(says([], counts(0))).toContain("pipeline.lastFinished time.justNow");
    for (const unsure of [says([], counts(2)), says([], null), says(null, counts(0), true)]) {
      expect(unsure).not.toContain("pipeline.nothingRunning");
    }
    expect(says([], counts(2))).toContain("pipeline.unheardRunning 2");
    expect(says(null, null, true)).toContain("pipeline.partFailed");
  });

  it("shows the tasks its workers report", () => {
    const shown = says([task], counts(1));
    expect(shown).toContain("/tasks/t1");
    expect(shown).not.toContain("pipeline.unheardRunning");
  });
});

describe("which nodes are here", () => {
  const node = (hostname: string, status: string): NetworkNode => ({
    node_id: hostname, hostname, os_type: "linux", providers: [], status, last_seen_at: now, capabilities: {},
  });
  const says = (nodes: NetworkNode[] | null) => renderToStaticMarkup(createElement(NodesSection, { nodes: read(nodes) }));

  it("keeps the silent ones apart, and says when none is here", () => {
    const some = says([node("awake", "online"), node("gone", "offline")]);
    expect(some.indexOf("awake")).toBeLessThan(some.indexOf("pipeline.silentNodes 1"));
    expect(some.indexOf("gone")).toBeGreaterThan(some.indexOf("pipeline.silentNodes 1"));
    expect(says([node("gone", "offline")])).toContain("pipeline.noNodesOnline");
    expect(says([])).toContain("pipeline.noNodes");
    expect(says(null)).not.toContain("pipeline.noNodes");
  });
});
