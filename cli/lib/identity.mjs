/**
 * Identity-first onboarding — runs on first use if no contributor_id in config.
 *
 * Interactive:   asks for name + primary identity (e.g. github:seeker71)
 * Non-interactive: takes a name from git config or the hostname and registers it.
 */

import { createInterface } from "node:readline/promises";
import { stdin, stdout } from "node:process";
import { execSync } from "node:child_process";
import { hostname } from "node:os";
import { createHash } from "node:crypto";
import { getContributorId, getContributorRecord, getExplicitApiKey, getApiKey, useContributor } from "./config.mjs";
import { errorText, get, post, request } from "./api.mjs";

const ONBOARD_PROVIDERS = ["github", "ethereum", "x", "discord", "email"];

async function prompt(rl, question) {
  const answer = await rl.question(question);
  return answer.trim();
}

/** Names to offer, best first: the git user name when it is one plain word, then this host's own. */
function detectNames() {
  const names = [];
  try {
    const gitUser = execSync("git config user.name", { encoding: "utf8", timeout: 3000 }).trim();
    if (/^[\w.\-]{1,64}$/.test(gitUser)) names.push(gitUser);
  } catch {}
  const hash = createHash("sha256").update(hostname()).digest("hex").slice(0, 8);
  names.push(`node-${hostname().split(".")[0].toLowerCase()}-${hash}`);
  return names;
}

/**
 * Get an API key for a name, and act as that name from then on. A free name
 * needs no proof; for one stored here, its own key is sent along.
 *
 * Returns the API's answer, or { failure, message } with nothing saved:
 *   held         someone already has a key for the name
 *   refused      the API does not take the request
 *   unreachable  nothing was decided
 */
export async function registerContributor(name, provider, providerId) {
  const ownKey = getExplicitApiKey() || getContributorRecord(name)?.api_key;
  const { ok, status, json, text } = await request("POST", "/api/onboard", {
    body: { name, provider, provider_id: providerId, display_name: name },
    headers: ownKey ? { "X-API-Key": ownKey } : {},
  });
  if (ok && json?.api_key) {
    useContributor(json);
    return json;
  }
  if (status === 409) {
    return {
      failure: "held",
      message:
        `The name '${name}' already has a key, which is not stored here.\n` +
        `  If it is yours:  coh identity recover "${name}" <github|ethereum|solana> <handle>\n` +
        `  Otherwise:       coh setup --reset --name <another name>`,
    };
  }
  if (status >= 400 && status < 500 && status !== 429) {
    return { failure: "refused", message: `The name '${name}' was not accepted: ${errorText(json)}` };
  }
  const reason = status ? `${status}: ${errorText(json)}` : text;
  return { failure: "unreachable", message: `Could not register '${name}' now (${reason}). Try again later.` };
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
 * The contributor to act as, with a key to do so. Registers one when there is
 * none yet, and throws rather than let work go out under a name not held here.
 */
export async function ensureIdentity() {
  const configured = getContributorId();
  // A key given for this run, or stored without saying whose it is.
  const unattributed = getExplicitApiKey() || !getContributorRecord(configured) && getApiKey();
  if (unattributed) {
    const caller = await get("/api/auth/whoami");
    if (caller?.source === "verified") return sameContributor(caller.contributor_id, configured);
    if (!caller) throw new Error("Could not ask the API whose key this is. Try again later.");
    // An operator's key belongs to no single contributor. Any other key is not known there.
    if (caller.source === "operator" && configured) return configured;
  }
  if (!configured) return stdin.isTTY ? welcome() : registerDetected();
  if (!getContributorRecord(configured)) {
    const { failure, message } = await registerContributor(configured);
    if (failure) throw new Error(message);
  }
  return configured;
}

function sameContributor(keyOwner, configured) {
  if (configured && configured !== keyOwner) {
    throw new Error(
      `The key in use belongs to '${keyOwner}', but you are set up as '${configured}'.\n` +
      `  Leave that key out, or run: coh identity set "${keyOwner}"`,
    );
  }
  return keyOwner;
}

/** Scripts and agents: take the first detected name that is free. */
async function registerDetected() {
  for (const name of detectNames()) {
    const { failure, message } = await registerContributor(name);
    if (!failure) {
      await linkGitEmail(name);
      console.error(`Registered as: ${name}`);
      console.error(`Link identity: coh identity link github <handle>`);
      return name;
    }
    console.error(message);
    if (failure === "unreachable") break;
  }
  throw new Error("No contributor name was registered. Run: coh setup --name <name>");
}

async function linkGitEmail(name) {
  try {
    const email = execSync("git config user.email", { encoding: "utf8", timeout: 3000 }).trim();
    if (email) await linkAccount(name, "email", email, name);
  } catch {}
}

/** Ask for a name until one is registered. */
async function askForName(rl) {
  const suggestions = detectNames();
  for (;;) {
    const name = await prompt(rl, `Your name [${suggestions[0]}]: `) || suggestions[0];
    const { failure, message, contributor_id: registered } = await registerContributor(name);
    if (!failure) return registered;
    if (failure === "unreachable") throw new Error(message);
    console.log(`\x1b[33m!\x1b[0m ${message}`);
    if (name === suggestions[0] && suggestions.length > 1) suggestions.shift();
  }
}

/** Guided onboarding for a person at a terminal. */
async function welcome() {
  const rl = createInterface({ input: stdin, output: stdout });

  console.log();
  console.log("\x1b[1mWelcome to the Coherence Network.\x1b[0m");
  console.log("Every contribution is traced, scored, and fairly attributed.");
  console.log();

  const name = await askForName(rl);
  console.log(`\x1b[32m✓\x1b[0m API key saved to ~/.coherence-network/keys.json`);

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
