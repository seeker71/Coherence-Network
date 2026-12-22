// Run the real CLI against a local stub of the API, each test in its own home folder.
import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { spawn } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const CLI = fileURLToPath(new URL("../bin/coh.mjs", import.meta.url));

/** A home folder and an API that answers from `routes`: "METHOD /path" -> (body, key) => [status, answer]. */
async function world(t, routes = {}, { keys, config = {}, gitUser = "alex" } = {}) {
  const home = mkdtempSync(join(tmpdir(), "coh-identity-"));
  const folder = join(home, ".coherence-network");
  mkdirSync(folder);
  const requests = [];
  const server = createServer(async (req, res) => {
    let text = "";
    for await (const chunk of req) text += chunk;
    const body = text ? JSON.parse(text) : null;
    const key = req.headers["x-api-key"];
    const route = `${req.method} ${req.url}`;
    requests.push({ route, body, key });
    const [status, answer] = (routes[route] || (() => [200, {}]))(body, key);
    res.writeHead(status, { "Content-Type": "application/json" }).end(JSON.stringify(answer));
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => {
    server.close();
    rmSync(home, { recursive: true, force: true });
  });

  const hub_url = `http://127.0.0.1:${server.address().port}`;
  writeFileSync(join(folder, "config.json"), JSON.stringify({ hub_url, ...config }));
  if (keys) writeFileSync(join(folder, "keys.json"), JSON.stringify(keys));
  writeFileSync(join(home, ".gitconfig"), `[user]\n\tname = ${gitUser}\n`);

  const env = { PATH: process.env.PATH, HOME: home, USERPROFILE: home };
  const coh = (args, { input = "", ...extra } = {}) =>
    new Promise((resolve) => {
      const child = spawn(process.execPath, [CLI, ...args], { cwd: home, env: { ...env, ...extra } });
      let output = "";
      child.stdout.on("data", (chunk) => (output += chunk));
      child.stderr.on("data", (chunk) => (output += chunk));
      child.on("close", (code) => resolve({ code, output }));
      child.stdin.end(input);
    });
  const saved = (name) => JSON.parse(readFileSync(join(folder, name), "utf8"));
  const sent = (route) => requests.filter((request) => request.route === route);
  return { coh, saved, sent, folder };
}

const onboard = (held = []) => ({
  "POST /api/onboard": ({ name }) =>
    held.includes(name)
      ? [409, { detail: "held" }]
      : [201, { contributor_id: name, api_key: `key-${name}`, provider: "name", provider_id: name }],
});
const ALICE = { contributor_id: "alice", api_key: "key-alice", provider: "github", provider_id: "al" };

test("switching names uses each name's own key and keeps the others", async (t) => {
  const { coh, saved, sent, folder } = await world(t, onboard(), {
    keys: { ...ALICE, repo_tokens: { repo: "token" } },
    config: { contributor_id: "alice" },
  });
  chmodSync(join(folder, "keys.json"), 0o644);
  for (const name of ["bob", "alice", "bob"]) {
    assert.equal((await coh(["identity", "set", name])).code, 0);
    await coh(["identity", "link", "discord", name]);
  }
  assert.deepEqual(
    sent("POST /api/identity/link").map(({ body, key }) => [body.contributor_id, key]),
    [["bob", "key-bob"], ["alice", "key-alice"], ["bob", "key-bob"]],
  );
  assert.equal(sent("POST /api/onboard").length, 1);
  const keys = saved("keys.json");
  assert.deepEqual(keys.contributors.alice, ALICE);
  assert.deepEqual([keys.contributor_id, keys.api_key, keys.provider], ["bob", "key-bob", "name"]);
  assert.deepEqual(keys.repo_tokens, { repo: "token" });
  if (process.platform !== "win32") {
    assert.equal(statSync(join(folder, "keys.json")).mode & 0o777, 0o600);
  }
});

test("a machine key without an owner is kept beside the contributor's own", async (t) => {
  const { coh, saved, sent } = await world(t, onboard(), { keys: { api_key: "machine" } });
  await coh(["identity", "set", "bob"]);
  await coh(["identity", "link", "discord", "b"]);
  assert.equal(saved("keys.json").api_key, "machine");
  assert.equal(sent("POST /api/identity/link")[0].key, "key-bob");
});

test("a refused name is not saved", async (t) => {
  const { coh, saved } = await world(t, onboard(["bob"]), { keys: ALICE, config: { contributor_id: "alice" } });
  const { code, output } = await coh(["identity", "set", "bob"]);
  assert.equal(code, 1);
  assert.match(output, /already has a key/);
  assert.equal(saved("config.json").contributor_id, "alice");
  assert.deepEqual(saved("keys.json"), ALICE);
});

test("a script whose git name is held works under this host's name", async (t) => {
  const { coh, saved, sent } = await world(t, onboard(["alex"]));
  assert.equal((await coh(["contribute", "--type", "code"])).code, 0);
  const [{ body, key }] = sent("POST /api/contributions/record");
  assert.match(body.contributor_id, /^node-/);
  assert.equal(key, `key-${body.contributor_id}`);
  assert.equal(saved("config.json").contributor_id, body.contributor_id);
});

test("no work is recorded under a name that has no key here", async (t) => {
  const cases = [
    [onboard(["alex"]), { config: { contributor_id: "alex" } }, /identity recover "alex"/],
    [{ "POST /api/onboard": () => [503, {}] }, {}, /Try again later/],
  ];
  for (const [routes, state, reason] of cases) {
    const { coh, saved, sent } = await world(t, routes, state);
    const { code, output } = await coh(["stake", "idea-1", "5"]);
    assert.equal(code, 1);
    assert.match(output, reason);
    assert.equal(sent("POST /api/ideas/idea-1/stake").length, 0);
    assert.equal(saved("config.json").contributor_id, state.config?.contributor_id);
  }
});

test("an explicit key wins, and is refused when it belongs to someone else", async (t) => {
  const whoami = { "GET /api/auth/whoami": () => [200, { authenticated: true, contributor_id: "carol", source: "verified" }] };
  const other = await world(t, whoami, { keys: ALICE, config: { contributor_id: "alice" } });
  const refused = await other.coh(["stake", "i", "5"], { COHERENCE_API_KEY: "key-carol" });
  assert.equal(refused.code, 1);
  assert.match(refused.output, /belongs to 'carol', but you are set up as 'alice'/);

  const fresh = await world(t, whoami);
  assert.equal((await fresh.coh(["--api-key", "key-carol", "stake", "i", "5"])).code, 0);
  const [stake] = fresh.sent("POST /api/ideas/i/stake");
  assert.deepEqual([stake.body.contributor_id, stake.key], ["carol", "key-carol"]);
});

test("a key stored without a name is asked whose it is", async (t) => {
  const operator = await world(t, {
    "GET /api/auth/whoami": () => [200, { authenticated: true, contributor_id: "system", source: "operator" }],
  }, { keys: { api_key: "key-machine" }, config: { contributor_id: "bob" } });
  assert.equal((await operator.coh(["stake", "i", "5"])).code, 0);
  assert.equal(operator.sent("POST /api/ideas/i/stake")[0].body.contributor_id, "bob");

  const carols = await world(t, {
    "GET /api/auth/whoami": () => [200, { authenticated: true, contributor_id: "carol", source: "verified" }],
  }, { keys: { api_key: "key-carol" } });
  assert.equal((await carols.coh(["stake", "i", "5"])).code, 0);
  assert.equal(carols.sent("POST /api/ideas/i/stake")[0].body.contributor_id, "carol");
  assert.equal(carols.sent("POST /api/onboard").length, 0);
});

test("no work goes out under a held name with a key the API does not know", async (t) => {
  for (const [whoami, reason] of [
    [() => [200, { authenticated: false }], /already has a key, which is not stored here/],
    [() => [503, {}], /Try again later/],
  ]) {
    const { coh, sent } = await world(t, {
      "GET /api/auth/whoami": whoami,
      "POST /api/onboard": () => [409, { detail: "held" }],
    }, { keys: { api_key: "stale" }, config: { contributor_id: "bob" } });
    const { code, output } = await coh(["stake", "i", "5"]);
    assert.equal(code, 1);
    assert.match(output, reason);
    assert.equal(sent("POST /api/ideas/i/stake").length, 0);
  }
});

test("validation refusals are printed in words", async (t) => {
  const refusal = () => [422, { detail: [{ loc: ["body", "provider"], msg: "Value error, unsupported provider 'twitter'" }] }];
  const { coh } = await world(t, { "POST /api/identity/link": refusal, "POST /api/onboard": refusal }, {
    keys: ALICE, config: { contributor_id: "alice" },
  });
  for (const args of [["identity", "link", "twitter", "x"], ["setup", "--reset", "--name", "b", "--provider", "twitter", "--id", "x"]]) {
    assert.match((await coh(args)).output, /: unsupported provider 'twitter'/);
  }
});

test("a proof goes back with the challenge's secret, and recovery stores the new key", async (t) => {
  const { coh, saved, sent } = await world(t, {
    "POST /api/auth/verify/challenge": ({ purpose }) => [200, { secret: `s-${purpose}`, message: "m", instructions: "Publish m" }],
    "POST /api/auth/verify/proof": () => [200, { verified: true }],
    "POST /api/auth/keys/recover": () => [201, { contributor_id: "bob", api_key: "key-new" }],
  }, { keys: ALICE, config: { contributor_id: "alice" } });

  assert.equal((await coh(["identity", "verify", "github", "al"], { input: "gist\n" })).code, 0);
  const [proof] = sent("POST /api/auth/verify/proof");
  assert.equal(proof.key, "key-alice");
  assert.deepEqual(proof.body, { contributor_id: "alice", provider: "github", provider_id: "al", proof: "gist", secret: "s-verify" });

  assert.equal((await coh(["identity", "recover", "bob", "github", "bo"], { input: "gist\n" })).code, 0);
  assert.equal(sent("POST /api/auth/keys/recover")[0].body.secret, "s-recover");
  assert.equal(saved("config.json").contributor_id, "bob");
  assert.equal(saved("keys.json").api_key, "key-new");
  assert.deepEqual(saved("keys.json").contributors.alice, ALICE);
});
