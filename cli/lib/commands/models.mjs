/**
 * coh usage — automation usage.
 *
 *   coh usage                               Show automation usage overview
 *   coh usage alerts                        Show active usage alerts
 */

import { get } from "../api.mjs";

export async function usageCommand(args) {
  const sub = (args[0] || "").toLowerCase();

  if (sub === "alerts") {
    return showAlerts();
  }

  return showUsage();
}

async function showUsage() {
  const data = await get("/api/automation/usage", { compact: true });
  if (!data) {
    console.log("\x1b[31m✗\x1b[0m Could not fetch usage data.");
    return;
  }

  console.log();
  console.log(`  \x1b[1mAUTOMATION USAGE\x1b[0m`);
  console.log(`  ${"─".repeat(50)}`);

  // Display provider overviews
  const providers = data.providers || data.provider_overviews || [];
  if (Array.isArray(providers)) {
    for (const p of providers) {
      const name = p.provider || p.name || "?";
      const status = p.status || p.health || "unknown";
      const icon = status === "healthy" || status === "ok" ? "\x1b[32m●\x1b[0m" :
                   status === "warning" ? "\x1b[33m●\x1b[0m" :
                   "\x1b[31m●\x1b[0m";
      console.log(`\n  ${icon} \x1b[1m${name}\x1b[0m  (${status})`);
      if (p.requests_used != null && p.requests_limit != null) {
        const pct = Math.round((p.requests_used / p.requests_limit) * 100);
        console.log(`    Requests: ${p.requests_used}/${p.requests_limit} (${pct}%)`);
      }
      if (p.tokens_used != null) {
        console.log(`    Tokens: ${Number(p.tokens_used).toLocaleString()}`);
      }
      if (p.cost_usd != null) {
        console.log(`    Cost: $${Number(p.cost_usd).toFixed(4)}`);
      }
    }
  }

  // External tool usage
  const tools = data.external_tool_events || [];
  if (Array.isArray(tools) && tools.length > 0) {
    console.log(`\n  \x1b[1mEXTERNAL TOOLS\x1b[0m (last ${tools.length})`);
    for (const t of tools.slice(0, 5)) {
      console.log(`    \x1b[2m${t.tool || t.tool_name || "?"}\x1b[0m  ${t.operation || ""}  ${t.status || ""}`);
    }
  }

  console.log();
}

async function showAlerts() {
  const data = await get("/api/automation/usage/alerts");
  if (!data) {
    console.log("\x1b[31m✗\x1b[0m Could not fetch alerts.");
    return;
  }

  const alerts = data.alerts || data || [];
  if (!Array.isArray(alerts) || alerts.length === 0) {
    console.log("  \x1b[32m✓\x1b[0m No active usage alerts.");
    return;
  }

  console.log();
  console.log(`  \x1b[1mUSAGE ALERTS\x1b[0m  (${alerts.length})`);
  console.log(`  ${"─".repeat(40)}`);

  for (const a of alerts) {
    const severity = a.severity || a.level || "info";
    const icon = severity === "critical" ? "\x1b[31m!\x1b[0m" :
                 severity === "warning" ? "\x1b[33m!\x1b[0m" :
                 "\x1b[36mi\x1b[0m";
    console.log(`  ${icon} ${a.message || a.description || JSON.stringify(a)}`);
  }
  console.log();
}
