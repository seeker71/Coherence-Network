/**
 * Agent commands
 *
 *   coh agent invite                   — shared AI-agent invitation (default)
 *   coh agent visibility               — what agents are doing now
 */

import { get } from "../api.mjs";
import { truncate } from "../ui/ansi.mjs";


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

export async function showAgentInvitation() {
  const data = await get("/api/agent/invitation");
  if (!data) { console.log("Could not fetch agent invitation."); return; }

  const B = "\x1b[1m", D = "\x1b[2m", R = "\x1b[0m";
  const C = "\x1b[36m", G = "\x1b[32m";

  console.log();
  console.log(`${B}  ${String(data.title || "Agent Invitation").toUpperCase()}${R}`);
  console.log(`  ${"─".repeat(74)}`);
  if (data.welcome) console.log(`  ${data.welcome}`);

  const center = data.center_of_gravity || {};
  if (center.plain || center.discernment || center.next_movement) {
    console.log();
    console.log(`  ${D}CENTER${R}`);
    if (center.plain) console.log(`  ${truncate(center.plain, 112)}`);
    if (center.discernment) console.log(`  ${truncate(center.discernment, 112)}`);
    if (center.next_movement) console.log(`  ${truncate(center.next_movement, 112)}`);
  }

  const core = data.core_frequency || {};
  if (core.quality) {
    console.log();
    console.log(`  ${D}CORE${R}`);
    console.log(`  ${C}${core.quality}${R} ${core.hz ? `${core.hz} Hz ` : ""}${core.meaning || ""}`);
    if (core.measurement_status) console.log(`  ${D}${core.measurement_status}${R}`);
  }

  const startPacket = data.agent_start_packet || {};
  if (startPacket.purpose || startPacket.lineage) {
    console.log();
    console.log(`  ${D}START PACKET${R}`);
    if (startPacket.purpose) console.log(`  ${truncate(startPacket.purpose, 112)}`);
    if (startPacket.lineage) console.log(`  ${truncate(startPacket.lineage, 112)}`);
    const startOrder = Array.isArray(startPacket.start_order) ? startPacket.start_order : [];
    if (startOrder.length) console.log(`  ${G}start${R} ${truncate(startOrder.slice(0, 4).join(" -> "), 96)}`);
    const form = startPacket.form || {};
    if (form.one_breath) console.log(`  ${G}form${R}  ${truncate(form.one_breath, 96)}`);
    const shift = startPacket.frequency_shift || {};
    const toward = Array.isArray(shift.shift_toward) ? shift.shift_toward : [];
    if (toward.length) console.log(`  ${G}shift${R} ${truncate(`toward ${toward.slice(0, 6).join(", ")}`, 96)}`);
  }

  const breaths = Array.isArray(data.practice_breaths) ? data.practice_breaths : [];
  if (breaths.length) {
    console.log();
    console.log(`  ${D}PRACTICE BREATHS${R}`);
    for (const item of breaths.slice(0, 4)) {
      const breath = String(item.breath || "").padEnd(10);
      console.log(`  ${G}${breath}${R} ${truncate(item.practice || "", 96)}`);
    }
  }

  const traceContract = data.return_trace_contract || {};
  const traceFields = Array.isArray(traceContract.fields) ? traceContract.fields : [];
  if (traceFields.length) {
    console.log();
    console.log(`  ${D}RETURN TRACE${R}`);
    if (traceContract.summary) console.log(`  ${truncate(traceContract.summary, 112)}`);
    for (const item of traceFields.slice(0, 6)) {
      const field = String(item.field || "").padEnd(12);
      console.log(`  ${G}${field}${R} ${truncate(item.return || "", 88)}`);
    }
  }

  const aliveNow = Array.isArray(data.what_is_alive_now) ? data.what_is_alive_now : [];
  if (aliveNow.length) {
    console.log();
    console.log(`  ${D}WHAT IS ALIVE NOW${R}`);
    for (const item of aliveNow.slice(0, 7)) {
      const surface = String(item.surface || "").padEnd(18);
      console.log(`  ${G}${surface}${R} ${truncate(item.summary || "", 92)}`);
    }
  }

  const released = Array.isArray(data.what_has_released) ? data.what_has_released : [];
  if (released.length) {
    console.log();
    console.log(`  ${D}WHAT HAS RELEASED${R}`);
    for (const item of released.slice(0, 5)) {
      console.log(`  - ${truncate(String(item), 96)}`);
    }
  }

  const surfaces = Array.isArray(data.entry_surfaces) ? data.entry_surfaces : [];
  if (surfaces.length) {
    console.log();
    console.log(`  ${D}ENTRY SURFACES${R}`);
    for (const surface of surfaces) {
      const label = String(surface.surface || "?").padEnd(4);
      console.log(`  ${G}${label}${R}  ${surface.door || surface.path || ""}`);
      if (surface.use) console.log(`        ${surface.use}`);
    }
  }

  const protocol = Array.isArray(data.attunement_protocol) ? data.attunement_protocol : [];
  if (protocol.length) {
    console.log();
    console.log(`  ${D}ATTUNEMENT${R}`);
    for (const item of protocol) {
      console.log(`  ${String(item.step || "").padEnd(18)} ${item.prompt || ""}`);
    }
  }

  const guidelines = Array.isArray(data.core_guidelines) ? data.core_guidelines : [];
  if (guidelines.length) {
    console.log();
    console.log(`  ${D}CORE GUIDELINES${R}`);
    for (const item of guidelines.slice(0, 5)) {
      console.log(`  - ${truncate(String(item), 96)}`);
    }
  }

  if (data.epistemic_note) {
    console.log();
    console.log(`  ${D}${data.epistemic_note}${R}`);
  }
  console.log();
}

export function handleAgent(args) {
  if (args[0] === "visibility") return showAgentVisibility();
  return showAgentInvitation();
}
