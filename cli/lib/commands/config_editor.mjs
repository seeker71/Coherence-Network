import { createInterface } from "node:readline/promises";
import { stdin, stdout } from "node:process";

import {
  CONFIG_FILE,
  loadConfig,
  setConfigValue,
  unsetConfigValue,
} from "../config.mjs";

function parseFlags(args) {
  // --local was how this file was named while the network's own could be edited here too.
  return {
    positional: args.filter((arg) => arg !== "--json" && arg !== "--local"),
    jsonMode: args.includes("--json"),
  };
}

function normalizeList(value) {
  if (Array.isArray(value)) {
    return value.map((item) => String(item).trim()).filter(Boolean);
  }
  return String(value || "")
    .split(/\r?\n|,/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function parseBoolean(value) {
  const normalized = String(value || "").trim().toLowerCase();
  if (["1", "true", "yes", "y", "on"].includes(normalized)) return true;
  if (["0", "false", "no", "n", "off"].includes(normalized)) return false;
  throw new Error(`Could not parse boolean value: ${value}`);
}

function coerceLocalValue(path, rawValue) {
  if (path === "cors.allowed_origins") {
    return normalizeList(rawValue);
  }
  if (path === "live_updates.global") {
    return parseBoolean(rawValue);
  }
  if (
    path === "live_updates.poll_ms"
    || path === "live_updates.router_refresh_every_ticks"
    || path === "health_proxy.failure_threshold"
    || path === "health_proxy.cooldown_ms"
  ) {
    return Number.parseInt(String(rawValue), 10);
  }
  if (path === "runtime_beacon.sample_rate") {
    return Number.parseFloat(String(rawValue));
  }
  return String(rawValue);
}

function printLocalConfig(config, { jsonMode = false } = {}) {
  if (jsonMode) {
    console.log(JSON.stringify({ config_path: CONFIG_FILE, fields: config }, null, 2));
    return;
  }
  console.log();
  console.log(`\x1b[1m  LOCAL CONFIG\x1b[0m`);
  console.log(`  ${"─".repeat(64)}`);
  console.log(`  Path: ${CONFIG_FILE}`);
  for (const [key, value] of Object.entries(config)) {
    console.log(`  ${key}: ${JSON.stringify(value)}`);
  }
  console.log();
}

export function showConfigCommand(args = []) {
  printLocalConfig(loadConfig(), parseFlags(args));
}

export function setConfigCommand(args = []) {
  const [path, ...valueParts] = parseFlags(args).positional;
  if (!path || !valueParts.length) {
    console.log("Usage: coh config set <path> <value>");
    return;
  }
  setConfigValue(path, coerceLocalValue(path, valueParts.join(" ")));
  console.log(`\x1b[32m✓\x1b[0m Updated ${path} in ${CONFIG_FILE}`);
}

export function unsetConfigCommand(args = []) {
  const [path] = parseFlags(args).positional;
  if (!path) {
    console.log("Usage: coh config unset <path>");
    return;
  }
  unsetConfigValue(path);
  console.log(`\x1b[32m✓\x1b[0m Removed ${path} from ${CONFIG_FILE}`);
}

async function promptValue(rl, label, currentValue) {
  const answer = (await rl.question(`${label} [${currentValue}]: `)).trim();
  return answer ? { action: "set", value: answer } : { action: "keep" };
}

export async function editConfigCommand() {
  const rl = createInterface({ input: stdin, output: stdout });

  try {
    const current = loadConfig();
    console.log(`Editing local config at ${CONFIG_FILE}`);
    const hub = await promptValue(rl, "hub_url", current.hub_url || "");
    if (hub.action === "set") {
      setConfigValue("hub_url", hub.value);
    }
    const contributor = await promptValue(rl, "contributor_id", current.contributor_id || "");
    if (contributor.action === "set") {
      setConfigValue("contributor_id", contributor.value);
    }
    console.log(`\x1b[32m✓\x1b[0m Local config updated at ${CONFIG_FILE}`);
  } finally {
    rl.close();
  }
}

export async function handleConfig(args = []) {
  const sub = args[0] || "show";
  const subArgs = args.slice(1);
  switch (sub) {
    case "show":
      return showConfigCommand(subArgs);
    case "set":
      return setConfigCommand(subArgs);
    case "unset":
      return unsetConfigCommand(subArgs);
    case "edit":
      return editConfigCommand();
    default:
      console.log("Usage: coh config <show|set|unset|edit> [args]");
  }
}
