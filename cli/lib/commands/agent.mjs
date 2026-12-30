/**
 * Agent commands
 *
 *   coh agent visibility               — what agents are doing now
 */

import { get } from "../api.mjs";

export async function showAgentVisibility() {
  const data = await get("/api/agent/visibility");
  if (!data) { console.log("Could not fetch agent visibility."); return; }

  const B = "\x1b[1m", D = "\x1b[2m", R = "\x1b[0m";
  const G = "\x1b[32m", RED = "\x1b[31m";

  console.log();
  console.log(`${B}  AGENT VISIBILITY${R}`);
  console.log(`  ${"─".repeat(60)}`);

  const overall = data.visibility_score ?? data.overall_score ?? data.score;
  if (overall != null) {
    const pct = typeof overall === "number" && overall <= 1 ? (overall * 100).toFixed(1) + "%" : overall;
    const numPct = parseFloat(String(pct));
    const color = numPct >= 70 ? G : RED;
    console.log(`  Score: ${color}${pct}${R}`);
  }

  for (const [k, v] of Object.entries(data)) {
    if (!["visibility_score", "overall_score", "score"].includes(k) && v != null && typeof v !== "object") {
      console.log(`  ${k.padEnd(25)} ${v}`);
    }
  }
  console.log();
}

export function handleAgent() {
  return showAgentVisibility();
}
