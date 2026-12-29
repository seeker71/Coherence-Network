import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import type { Phase, Pulse } from "@/app/dashboard/data";
import { DecisionsSection, HoldUpSection, IdeasSection, PhasesSection } from "@/app/dashboard/PulseSections";

vi.mock("@/components/MessagesProvider", () => {
  const t = (key: string, vars?: Record<string, unknown>) => [key, ...Object.values(vars ?? {})].join(" ");
  return { useT: () => t, useLocale: () => "en" };
});

const phase = (also: Partial<Phase> = {}): Phase => ({
  completed: 0, failed: 0, success_rate: null, pending: 0, running: 0, needs_decision: 0, last_finished: null, ...also,
});
const pulse = (also: Partial<Pulse> = {}): Pulse => ({
  window_days: 7,
  phase_stats: { spec: phase() },
  bottleneck: { type: null, phase: null },
  ideas: {
    total_in_portfolio: 6, without_spec: 5, advancing_count: 0, stuck_count: 0, full_cycle_count: 0, advancing: [], stuck: [],
  },
  needs_decision: [],
  needs_decision_count: 0,
  ...also,
});
const holdUp = (data: Pulse | null, failed = false) =>
  renderToStaticMarkup(createElement(HoldUpSection, { pulse: { data, at: data && Date.now(), failed } }));

describe("what holds the work up", () => {
  it("names it, with its numbers", () => {
    const waiting = { spec: phase({ pending: 3 }), impl: phase({ pending: 4 }) };
    expect(holdUp(pulse({ phase_stats: waiting, bottleneck: { type: "stalled", phase: null } }))).toContain("stalledMore 7 7");
    const failing = { impl: phase({ completed: 1, failed: 4, success_rate: 0.2 }) };
    const says = holdUp(pulse({ phase_stats: failing, bottleneck: { type: "phase_failing", phase: "impl" } }));
    expect(says).toContain("dashboard.failing dashboard.phase.impl");
    expect(says).toContain("failingMore 20 7");
  });

  it("calls an empty workshop quiet, not flowing and not short of plans", () => {
    const quiet = holdUp(pulse({ bottleneck: { type: "spec_starvation", phase: "spec" } }));
    expect(quiet).toContain("dashboard.idle");
    expect(quiet).not.toContain("dashboard.unplanned");
    expect(holdUp(pulse({ phase_stats: { spec: phase({ running: 1 }) } }))).toContain("dashboard.flowing");
  });

  it("claims nothing when it could not be read", () => {
    const unread = holdUp(null, true);
    expect(unread).toContain("pipeline.partFailed");
    expect(unread).not.toMatch(/dashboard\.(idle|flowing|stalled)/);
  });
});

describe("the parts of the pulse", () => {
  it("gives no rate where nothing finished", () => {
    const shown = renderToStaticMarkup(createElement(PhasesSection, {
      pulse: pulse({ phase_stats: { spec: phase(), impl: phase({ completed: 1, failed: 3 }), odd: phase() } }),
    }));
    expect(shown).toContain("dashboard.none");
    expect(shown).toContain("dashboard.okOf 1 4");
    expect(shown).toContain(">odd<");
    expect(shown).not.toContain("0%");
  });

  it("counts all, and shows a few", () => {
    const task = (n: number) => ({ task_id: `t${n}`, task_type: "impl", idea_name: "", decision_prompt: "how?", updated_at: null });
    const shown = renderToStaticMarkup(createElement(DecisionsSection, {
      pulse: pulse({ needs_decision: Array.from({ length: 9 }, (_, n) => task(n)), needs_decision_count: 40 }),
    }));
    expect(shown).toContain("dashboard.decisions 40");
    expect(shown.match(/\/tasks\/t\d/g)).toHaveLength(5);
    expect(renderToStaticMarkup(createElement(IdeasSection, { pulse: pulse() }))).toContain("dashboard.noIdeas 6");
  });
});
