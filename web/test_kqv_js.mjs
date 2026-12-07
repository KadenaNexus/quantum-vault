// Checks web/site/kqv.js against the vectors made by the Python signing tool.
// Run: node web/test_kqv_js.mjs
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import assert from "node:assert/strict";
import * as kqv from "./site/kqv.js";

const here = path.dirname(fileURLToPath(import.meta.url));
const text = readFileSync(path.join(here, "..", "tests", "vectors.repl"), "utf8");
const v = JSON.parse(text.slice(text.indexOf("(env-data") + 9, text.lastIndexOf(")")));
const words = await kqv.loadWordlist(readFileSync(path.join(here, "site", "bip39_english.txt"), "utf8"));
const PHRASE = Array(23).fill("abandon").concat("art").join(" ");

assert.equal(kqv.ph("hello"), kqv.PACT_HELLO);
assert.equal(kqv.ph(""), "DldRwCblQ7Loqy6wYJnaodHl30d3j3eH-qtFzfEv46g");
assert.equal(kqv.ph("x".repeat(128)).length, 43);
assert.equal(kqv.amountUnits("1.5"), 1500000000000n);
assert.equal(kqv.amountUnits("0.000000000001"), 1n);
assert.equal(kqv.amountText(1500000000000n), "1.5");
assert.equal(kqv.amountText(10n ** 12n), "1.0");
assert.equal(kqv.amountText(1n), "0.000000000001");
for (const bad of ["0", "-1", "0.0000000000001", "abc", "1e3", "1.00000000000000000000000000001", "+1", "1.", ".5", "NaN"]) assert.throws(() => kqv.amountUnits(bad));

const t0 = Date.now();
const vault = await kqv.Vault.create(words, PHRASE, "development", "1", "nexus-test.quantum-vault-v2");
assert.equal(vault.salt, v.salt);
assert.equal(vault.vaultId, v["vault-id"]);
assert.equal(vault.fingerprint(0), v.fp0);
assert.equal(vault.fingerprint(1), v.fp1);
assert.equal(vault.fingerprint(2), v.fp2);

const w0 = vault.sign(0, v["alice-account"], "1.5");
assert.equal(w0.digest, v.digest0);
assert.equal(kqv.digits(w0.digest).map((d) => d.toString(16)).join(""), v["digits0-hex"]);
assert.deepEqual(w0.signature, v.sig0);
const w1 = vault.sign(1, v["bob-account"], "0.250000000001");
assert.equal(w1.digest, v.digest1);
assert.deepEqual(w1.signature, v.sig1);
console.log(`vault + 2 signatures in ${Date.now() - t0} ms`);

// long inputs (multi-block) agree with Python through the fingerprint check above;
// a changed message must not verify
const fp = kqv.signatureFingerprint(vault.domain, "1", vault.salt, 0, kqv.messageDigest(vault.domain, "1", vault.vaultId, 0, v["alice-account"], "1.6", w0["next-fingerprint"]), w0.signature);
assert.notEqual(fp, vault.fingerprint(0));

const p = await kqv.newPhrase(words);
assert.equal(p.split(" ").length, 24);
assert.equal(await kqv.checkPhrase(words, p), p);
await assert.rejects(kqv.checkPhrase(words, PHRASE.replace(/art$/, "zoo")));
await assert.rejects(kqv.checkPhrase(words, "abandon abandon"));
for (const bad of ["alice", "k:abc", "k:" + "A".repeat(64), "c:" + "a".repeat(43), "r:some.keyset"]) assert.throws(() => vault.sign(0, bad, "1"));
const other = await kqv.Vault.create(words, PHRASE, "mainnet01", "1", "nexus-test.quantum-vault-v2");
assert.notEqual(other.salt, vault.salt);
assert.notEqual(other.fingerprint(0), vault.fingerprint(0));
assert.equal(vault.sign(0, v["alice-account"], "2").amount, "2.0");
console.log("kqv.js matches the Python signing tool on all vectors");
