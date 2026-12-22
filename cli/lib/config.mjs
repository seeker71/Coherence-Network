/**
 * Config loader — reads/writes ~/.coherence-network/config.json
 * Same file as the Python CLI and API use.
 */

import { chmodSync, readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { join } from "node:path";
import { homedir } from "node:os";

export const CONFIG_DIR = join(homedir(), ".coherence-network");
export const CONFIG_FILE = join(CONFIG_DIR, "config.json");

const DEFAULT_HUB_URL = "https://api.coherencycoin.com";
const DEFAULT_TIMEOUT_MS = 12_000;

// ── Environment variables honored by the CLI ──────────────────────────────
// Precedence for every resolver below is:
//   1. in-process override set by a global flag (--api-url, --api-key, --timeout)
//   2. environment variable  (COHERENCE_API_URL, COHERENCE_API_KEY, COHERENCE_TIMEOUT_MS)
//   3. ~/.coherence-network/keys.json   (for secrets only; the key of the configured contributor)
//   4. ~/.coherence-network/config.json (for non-secret values)
//   5. hardcoded default
//
// Rationale: CI/CD often cannot persist a config file but always has env vars.
// Interactive users still get a config file. Both coexist; env vars win when set.

const ENV_API_URL = "COHERENCE_API_URL";
const ENV_API_KEY = "COHERENCE_API_KEY";
const ENV_TIMEOUT_MS = "COHERENCE_TIMEOUT_MS";

let _apiUrlOverride = null;
let _apiKeyOverride = null;
let _timeoutOverride = null;

function readEnv(name) {
  const raw = process.env[name];
  if (raw === undefined || raw === null) return null;
  const trimmed = String(raw).trim();
  return trimmed.length ? trimmed : null;
}

function ensureConfigDir() {
  if (!existsSync(CONFIG_DIR)) {
    mkdirSync(CONFIG_DIR, { recursive: true });
  }
}

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function deepMerge(base, updates) {
  if (!isPlainObject(base) || !isPlainObject(updates)) {
    return updates;
  }
  const merged = { ...base };
  for (const [key, value] of Object.entries(updates)) {
    if (isPlainObject(value) && isPlainObject(merged[key])) {
      merged[key] = deepMerge(merged[key], value);
      continue;
    }
    merged[key] = value;
  }
  return merged;
}

function splitConfigPath(path) {
  return String(path || "")
    .split(".")
    .map((part) => part.trim())
    .filter(Boolean);
}

function cloneConfig(value) {
  return JSON.parse(JSON.stringify(value));
}

export function loadConfig() {
  try {
    const raw = readFileSync(CONFIG_FILE, "utf-8");
    return JSON.parse(raw);
  } catch {
    return {};
  }
}

export function saveConfig(updates) {
  const config = deepMerge(loadConfig(), updates);
  ensureConfigDir();
  writeFileSync(CONFIG_FILE, JSON.stringify(config, null, 2) + "\n");
  return config;
}

export function getContributorId() {
  const id = loadConfig().contributor_id || loadKeys().contributor_id;
  return String(id || "").trim() || null;
}

/** Resolution source label for `coh identity` (R4). */
export function getContributorSource() {
  if (loadConfig().contributor_id) return "config.json";
  return getContributorId() ? "keys.json" : "none";
}

export function setApiUrlOverride(url) {
  const trimmed = String(url || "").trim();
  _apiUrlOverride = trimmed || null;
}

export function setApiKeyOverride(key) {
  const trimmed = String(key || "").trim();
  _apiKeyOverride = trimmed || null;
}

export function setTimeoutOverride(ms) {
  const n = Number(ms);
  _timeoutOverride = Number.isFinite(n) && n > 0 ? n : null;
}

export function getHubUrl() {
  if (_apiUrlOverride) return _apiUrlOverride;
  const fromEnv = readEnv(ENV_API_URL);
  if (fromEnv) return fromEnv;
  const config = loadConfig();
  return (
    config.hub_url ||
    config.web?.api_base_url ||
    config.agent_providers?.api_base_url ||
    DEFAULT_HUB_URL
  );
}

export function getHubUrlSource() {
  if (_apiUrlOverride) return "--api-url flag";
  if (readEnv(ENV_API_URL)) return `${ENV_API_URL} env var`;
  const config = loadConfig();
  if (config.hub_url) return "config.json hub_url";
  if (config.web?.api_base_url) return "config.json web.api_base_url";
  if (config.agent_providers?.api_base_url) return "config.json agent_providers.api_base_url";
  return "default";
}

export function getTimeoutMs() {
  if (_timeoutOverride != null) return _timeoutOverride;
  const fromEnv = readEnv(ENV_TIMEOUT_MS);
  if (fromEnv) {
    const n = Number(fromEnv);
    if (Number.isFinite(n) && n > 0) return n;
  }
  const fromConfig = loadConfig().timeout_ms;
  if (fromConfig != null) {
    const n = Number(fromConfig);
    if (Number.isFinite(n) && n > 0) return n;
  }
  return DEFAULT_TIMEOUT_MS;
}

const KEYS_FILE = join(CONFIG_DIR, "keys.json");
const CONTEXT_FILE = join(CONFIG_DIR, "context.json");

export function loadKeys() {
  try {
    return JSON.parse(readFileSync(KEYS_FILE, "utf-8"));
  } catch {
    return {};
  }
}

export function saveKeys(updates) {
  const keys = { ...loadKeys(), ...updates };
  ensureConfigDir();
  writeFileSync(KEYS_FILE, JSON.stringify(keys, null, 2) + "\n", { mode: 0o600 });
  chmodSync(KEYS_FILE, 0o600); // the mode above applies only to a new file
  return keys;
}

// keys.json holds one record per contributor under `contributors`. Its top level
// repeats the record in use: that is the single-key shape earlier versions wrote
// and other programs still read. A top-level api_key without a contributor_id was
// put there by hand for the whole machine, and is left as it is.
const KEY_FIELDS = ["contributor_id", "api_key", "provider", "provider_id", "created_at", "scopes"];

function keyRecord(source) {
  return Object.fromEntries(KEY_FIELDS.map((field) => [field, source[field]]));
}

/** The stored key of this contributor and what came with it, or null. */
export function getContributorRecord(name) {
  const keys = loadKeys();
  const record = keys.contributor_id === name ? keys : keys.contributors?.[name];
  return record?.api_key ? keyRecord(record) : null;
}

/** Act as the contributor of this record from now on; every other stored key is kept. */
export function useContributor(record) {
  const keys = loadKeys();
  const current = keyRecord(record);
  const contributors = { ...keys.contributors };
  if (keys.contributor_id) contributors[keys.contributor_id] = keyRecord(keys);
  contributors[current.contributor_id] = current;
  const machineKey = keys.api_key && !keys.contributor_id;
  saveKeys(machineKey ? { contributors } : { ...current, contributors });
  saveConfig({ contributor_id: current.contributor_id });
}

export function loadContext() {
  try {
    return JSON.parse(readFileSync(CONTEXT_FILE, "utf-8"));
  } catch {
    return {};
  }
}

export function saveContext(updates) {
  const context = { ...loadContext(), ...updates };
  ensureConfigDir();
  writeFileSync(CONTEXT_FILE, JSON.stringify(context, null, 2) + "\n");
  return context;
}

export function getFocus() {
  const context = loadContext();
  return {
    idea_id: context.focused_idea_id || null,
    task_id: context.focused_task_id || null
  };
}

/** The key named for this run alone, which wins over every stored one. */
export function getExplicitApiKey() {
  return _apiKeyOverride || readEnv(ENV_API_KEY);
}

export function getApiKey() {
  const keys = loadKeys();
  return (
    getExplicitApiKey() ||
    getContributorRecord(getContributorId())?.api_key ||
    (!keys.contributor_id && keys.api_key) ||
    loadConfig().auth?.api_key ||
    null
  );
}

export function getAdminKey() {
  return loadConfig().auth?.admin_key || null;
}

export function getExecuteToken() {
  return loadConfig().agent_executor?.execute_token || null;
}

export function getCliProvider() {
  return loadConfig().cli?.provider || "cli";
}

/**
 * Workspace resolution — persistent default lives in config.json under the
 * top-level `workspace` key (falls back to "coherence-network"). A session
 * override can be set by the `--workspace` flag via setActiveWorkspaceOverride.
 *
 * No environment variables are read or written. All state flows through
 * config.json or an in-process override.
 */
export const DEFAULT_WORKSPACE_ID = "coherence-network";
let _activeWorkspaceOverride = null;

export function setActiveWorkspaceOverride(workspaceId) {
  const id = String(workspaceId || "").trim();
  _activeWorkspaceOverride = id || null;
}

export function getActiveWorkspaceOverride() {
  return _activeWorkspaceOverride;
}

export function getActiveWorkspace() {
  if (_activeWorkspaceOverride) return _activeWorkspaceOverride;
  const fromFile = loadConfig().workspace;
  if (fromFile && String(fromFile).trim()) return String(fromFile).trim();
  return DEFAULT_WORKSPACE_ID;
}

export function getActiveWorkspaceSource() {
  if (_activeWorkspaceOverride) return "--workspace flag";
  const fromFile = loadConfig().workspace;
  if (fromFile && String(fromFile).trim()) return "config.json";
  return "default";
}

export function getCliActiveTaskId() {
  return loadConfig().cli?.active_task_id || null;
}

export function getConfigValue(path) {
  const parts = splitConfigPath(path);
  let current = loadConfig();
  for (const part of parts) {
    if (!isPlainObject(current) || !(part in current)) {
      return undefined;
    }
    current = current[part];
  }
  return current;
}

export function setConfigValue(path, value) {
  const parts = splitConfigPath(path);
  if (!parts.length) {
    throw new Error("Config path is required.");
  }
  const config = cloneConfig(loadConfig());
  let node = config;
  for (const key of parts.slice(0, -1)) {
    if (!isPlainObject(node[key])) {
      node[key] = {};
    }
    node = node[key];
  }
  node[parts.at(-1)] = value;
  ensureConfigDir();
  writeFileSync(CONFIG_FILE, JSON.stringify(config, null, 2) + "\n");
  return config;
}

export function unsetConfigValue(path) {
  const parts = splitConfigPath(path);
  if (!parts.length) {
    throw new Error("Config path is required.");
  }
  const config = cloneConfig(loadConfig());
  let node = config;
  for (const key of parts.slice(0, -1)) {
    if (!isPlainObject(node[key])) {
      return config;
    }
    node = node[key];
  }
  delete node[parts.at(-1)];
  ensureConfigDir();
  writeFileSync(CONFIG_FILE, JSON.stringify(config, null, 2) + "\n");
  return config;
}
