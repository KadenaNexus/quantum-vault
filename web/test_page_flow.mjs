// Drives the gateway the way the page does. Used by web/test_gateway.py.
// Run: GATEWAY=http://127.0.0.1:4071 node web/test_page_flow.mjs
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import assert from "node:assert/strict";
import * as kqv from "./site/kqv.js";

const base = process.env.GATEWAY;
const here = path.dirname(fileURLToPath(import.meta.url));
const words = await kqv.loadWordlist(readFileSync(path.join(here, "site", "bip39_english.txt"), "utf8"));

async function api(name, body = {}) {
  const res = await fetch(`${base}/api/${name}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return { status: res.status, ...(await res.json()) };
}
const step = (text) => console.log(`[ok] ${text}`);

for (const file of ["/", "/kqv.js", "/app.js", "/theme.js", "/bip39_english.txt", "/nexus-mark.png"]) {
  const res = await fetch(base + file);
  assert.equal(res.status, 200, file);
  assert.match(res.headers.get("x-robots-tag"), /noindex/);
}
assert.equal((await fetch(base + "/../server/vault_gateway.py")).status, 404);
assert.equal((await fetch(base + "/etc/passwd")).status, 404);
step("page files are served, nothing else");

const info = await api("info");
assert.equal(info.network, "development");
const vault = await kqv.Vault.create(words, await kqv.newPhrase(words), info.network, info.chain, info.module);
assert.equal((await api("vault", { vaultId: vault.vaultId })).exists, false);

let res = await api("create", { salt: vault.salt, fingerprint: vault.fingerprint(0) });
assert.equal(res.ok, true, JSON.stringify(res));
step(`vault created (gas ${res.gas}, limit ${res.gasLimit})`);
res = await api("create", { salt: vault.salt, fingerprint: vault.fingerprint(0) });
assert.equal(res.status, 400);
step("creating it twice is refused before anything is sent");

assert.equal((await api("deposit", { vaultId: vault.vaultId, amount: "11" })).status, 400);
assert.equal((await api("deposit", { vaultId: vault.vaultId, amount: "1e3" })).status, 400);
res = await api("deposit", { vaultId: vault.vaultId, amount: "2.5" });
assert.equal(res.ok, true, JSON.stringify(res));
let state = await api("vault", { vaultId: vault.vaultId });
assert.equal(Number(state.balance), 2.5);
assert.equal(state.counter, 0);
assert.equal(state.fingerprint, vault.fingerprint(0));
step("deposit of 2.5 arrived; larger and malformed amounts refused");

const recipient = "k:" + "c".repeat(64);
assert.deepEqual((({ exists, payable }) => ({ exists, payable }))(await api("recipient", { recipient })), { exists: false, payable: true });
assert.equal((await api("recipient", { recipient: "k:abc" })).status, 400);
assert.equal((await api("recipient", { recipient: recipient + "\n" })).status, 400);
const w = vault.sign(0, recipient, "1.25");
assert.equal(w.amount, "1.25");
const body = { vaultId: vault.vaultId, recipient, amount: w.amount, nextFingerprint: w["next-fingerprint"], signature: w.signature };
assert.equal((await api("withdraw", { ...body, amount: "1.26" })).status, 400);
assert.equal((await api("withdraw", { ...body, recipient: "k:" + "d".repeat(64) })).status, 400);
assert.equal((await api("withdraw", { ...body, signature: w.signature.slice(1) })).status, 400);
assert.equal((await api("withdraw", { ...body, recipient: 'k:x" (coin.transfer' })).status, 400);
step("changed amount, changed recipient, short signature and odd input refused");

res = await api("withdraw", body);
assert.equal(res.ok, true, JSON.stringify(res));
step(`withdrawal mined (gas ${res.gas}, limit ${res.gasLimit}, ${res.bytes} bytes)`);
state = await api("vault", { vaultId: vault.vaultId });
assert.equal(Number(state.balance), 1.25);
assert.equal(state.counter, 1);
assert.equal(state.fingerprint, vault.fingerprint(1));
assert.equal((await api("withdraw", body)).status, 400);
step("vault moved to key 1; replay refused");
const paid = await api("recipient", { recipient });
assert.equal(paid.exists, true);
assert.equal(paid.payable, true);
step("recipient check: new account payable, paid account has the guard its name stands for");

assert.equal((await api("nothing")).status, 404);
console.log("page flow ok");
