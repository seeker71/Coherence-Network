/**
 * Identity-first onboarding — runs on first use if no contributor_id in config.
 *
 * Interactive:   asks for name + primary identity (e.g. github:seeker71)
 * Non-interactive: auto-generates from git config or hostname — then registers with the network.
 */

import { createInterface } from "node:readline/promises";
import { stdin, stdout } from "node:process";
import { execSync } from "node:child_process";
import { hostname } from "node:os";
import { createHash } from "node:crypto";
import { getApiKey, getContributorId, parseContributorId, saveConfig, saveKeys } from "./config.mjs";
import { post } from "./api.mjs";

const ONBOARD_PROVIDERS = ["github", "ethereum", "x", "discord", "email"];

async function prompt(rl, question) {
  const answer = await rl.question(question);
  return answer.trim();
}

/**
 * Try to detect identity from local context:
 *   1. git config user.name (most developers have this)
 *   2. hostname-based hash (last resort)
 */
function detectIdentity() {
  // 1. Git config
  try {
    const gitUser = parseContributorId(
      execSync("git config user.name", { encoding: "utf8", timeout: 3000 }),
    );
    if (gitUser) {
      return { id: gitUser, source: "git" };
    }
  } catch {}

  // 2. Hostname hash
  const hash = createHash("sha256").update(hostname()).digest("hex").slice(0, 8);
  return { id: `node-${hostname().split(".")[0].toLowerCase()}-${hash}`, source: "hostname" };
}

/**
 * Get an API key for a name and save it. A free name needs no proof; for a name
 * that already has a key, the key in use here is sent along by the client.
 * Returns the API's answer, or null after the client has printed why not.
 */
export async function registerContributor(name, provider = "name", providerId = name) {
  const result = await post("/api/onboard", {
    name,
    provider,
    provider_id: providerId,
    display_name: name,
  });
  if (!result?.api_key) return null;
  saveKeys({
    contributor_id: result.contributor_id,
    api_key: result.api_key,
    provider: result.provider,
    provider_id: result.provider_id,
    created_at: result.created_at,
    scopes: result.scopes,
  });
  saveConfig({ contributor_id: result.contributor_id });
  return result;
}

/** Link one identity to a contributor; true when it was linked. */
export async function linkAccount(contributorId, provider, providerId, displayName = providerId) {
  const result = await post("/api/identity/link", {
    contributor_id: contributorId,
    provider,
    provider_id: providerId,
    display_name: displayName,
  });
  return result !== null;
}

/**
 * Ensure the user has a contributor identity and a key to act as it.
 * If not, run guided onboarding (interactive) or auto-detect (non-interactive).
 */
export async function ensureIdentity() {
  const id = parseContributorId(getContributorId());
  if (id) {
    if (!getApiKey()) await registerContributor(id);
    return id;
  }

  // Non-interactive environment — auto-detect and register silently
  if (!stdin.isTTY) {
    const detected = detectIdentity();
    saveConfig({ contributor_id: detected.id });
    if (!(await registerContributor(detected.id))) {
      console.error(`No API key yet for ${detected.id}. Run: coh setup`);
      return detected.id;
    }

    // Try to link git identity too
    try {
      const gitUser = execSync("git config user.name", { encoding: "utf8", timeout: 3000 }).trim();
      const gitEmail = execSync("git config user.email", { encoding: "utf8", timeout: 3000 }).trim();
      if (gitEmail) await linkAccount(detected.id, "email", gitEmail, gitUser || detected.id);
    } catch {}

    console.error(`Registered as: ${detected.id} (from ${detected.source})`);
    console.error(`Link identity: coh identity link github <handle>`);
    return detected.id;
  }

  // Interactive — guided onboarding
  const rl = createInterface({ input: stdin, output: stdout });

  console.log();
  console.log("\x1b[1mWelcome to the Coherence Network.\x1b[0m");
  console.log("Every contribution is traced, scored, and fairly attributed.");
  console.log();

  // Suggest detected identity
  const detected = detectIdentity();
  const name = await prompt(rl, `Your name [${detected.id}]: `) || detected.id;

  saveConfig({ contributor_id: name });
  if (await registerContributor(name)) {
    console.log(`\x1b[32m✓\x1b[0m API key saved to ~/.coherence-network/keys.json`);
  } else {
    console.log(`\x1b[33m!\x1b[0m No API key yet for ${name}. Run: coh setup`);
    rl.close();
    return name;
  }

  console.log();
  console.log("Link an identity to get credit for your work.");
  console.log("Format: provider:handle (e.g. github:seeker71)");
  console.log();

  const linkAndTell = async (provider, handle) => {
    if (await linkAccount(name, provider, handle)) {
      console.log(`  \x1b[32m✓\x1b[0m Linked ${provider}:${handle}`);
    } else {
      console.log(`  \x1b[33m!\x1b[0m Could not link. Try later: coh identity link ${provider} ${handle}`);
    }
  };

  // Ask for primary identity
  const primary = await prompt(rl, "Primary identity (e.g. github:seeker71): ");
  const [primaryProvider, primaryHandle] = primary.split(":", 2);
  if (primaryProvider && primaryHandle) {
    await linkAndTell(primaryProvider.toLowerCase(), primaryHandle);
  }

  // Offer additional providers
  console.log();
  const more = await prompt(rl, "Link more accounts? (y/n): ");
  if (more.toLowerCase() === "y" || more.toLowerCase() === "yes") {
    for (const provider of ONBOARD_PROVIDERS) {
      const value = await prompt(rl, `  ${provider} handle (enter to skip): `);
      if (value) await linkAndTell(provider, value);
    }
  }

  console.log();
  console.log(`\x1b[32m✓\x1b[0m Registered as: ${name}`);
  console.log(`Config saved to ~/.coherence-network/config.json`);
  console.log(`Link more anytime: coh identity link <provider> <handle>`);
  console.log();

  rl.close();
  return name;
}
