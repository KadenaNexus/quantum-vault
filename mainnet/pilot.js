// Kadena Quantum Vault – mainnet pilot page.
// The page builds each transaction, tries it on the node (nothing is sent), asks the
// wallet to sign it, checks the wallet's answer, and only then sends it.
// No key of the gas-paying account ever reaches this page.
import * as kqv from "./kqv.js";

const DEFAULTS = {
  node: "https://api.chainweb-community.org",
  network: "mainnet01",
  chain: "1",
  module: "free.quantum-vault-v2",
  maxVault: 5,          // most KDA this page lets the vault hold
  gasPrice: 0.000001,
  ttl: 900,
  explorer: "https://kadenascan.com/transactions/",
};

// Settings can be changed from the address bar only to point at a node on this
// same computer (used by the automatic test of this page).
const CFG = (() => {
  const q = new URLSearchParams(location.search), cfg = { ...DEFAULTS };
  const node = q.get("node");
  if (node && /^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(node)) {
    cfg.node = node;
    if (/^[a-z0-9-]{1,40}$/.test(q.get("network") || "")) cfg.network = q.get("network");
    if (/^\d{1,2}$/.test(q.get("chain") || "")) cfg.chain = q.get("chain");
    cfg.explorer = "";
    cfg.poll = 300;
  }
  return cfg;
})();
const NS = CFG.module.split(".")[0];
const API = `${CFG.node}/chainweb/0.0/${CFG.network}/chain/${CFG.chain}/pact/api/v1`;
const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const HEX64 = /^[0-9a-f]{64}$/, HEX128 = /^[0-9a-f]{128}$/, AMOUNT = /^(0|[1-9]\d{0,5})(\.\d{1,12})?$/;

const S = { account: null, pub: null, vault: null, words: null, lastWithdrawal: null, busy: false };

// ---------------------------------------------------------------- log + state
function log(text) {
  const t = new Date().toLocaleTimeString("en-GB");
  $("log").textContent += `[${t}] ${text}\n`;
  $("log").scrollTop = $("log").scrollHeight;
}
function state(id, text, kind) {
  const el = $(id);
  el.textContent = text;
  el.className = "state" + (kind ? " " + kind : "");
}
function link(id, text, rk, kind) {
  state(id, text, kind);
  if (rk && CFG.explorer) {
    const a = document.createElement("a");
    a.href = CFG.explorer + rk; a.target = "_blank"; a.rel = "noopener noreferrer"; a.textContent = " View the transaction";
    $(id).appendChild(a);
  }
}
function open(card, on = true) { $(card).classList.toggle("off", !on); }
function done(card) { $(card).classList.add("done"); }
function enable(ids, on = true) { for (const id of ids) $(id).disabled = !on; }

async function guarded(stateId, work) {
  if (S.busy) return;
  S.busy = true;
  const buttons = [...document.querySelectorAll("button")].filter((b) => !b.disabled && b.id !== "copylog");
  buttons.forEach((b) => (b.disabled = true));
  try {
    await work();
  } catch (err) {
    const msg = err && err.message ? err.message : String(err);
    state(stateId, "Stopped: " + msg, "bad");
    log("STOPPED: " + msg);
  } finally {
    buttons.forEach((b) => (b.disabled = false));
    S.busy = false;
    refreshButtons();
  }
}

// ---------------------------------------------------------------- node calls
function literal(amount) { return amount.includes(".") ? amount : amount + ".0"; }

function buildCmd(code, data, caps, gasLimit) {
  if (!S.pub) throw new Error("Connect the wallet first");
  return JSON.stringify({
    networkId: CFG.network,
    payload: { exec: { data, code } },
    signers: [{ pubKey: S.pub, scheme: "ED25519", clist: caps }],
    meta: {
      creationTime: Math.floor(Date.now() / 1000) - 30, ttl: CFG.ttl, gasLimit,
      chainId: CFG.chain, gasPrice: CFG.gasPrice, sender: S.account,
    },
    nonce: "kqv-pilot:" + new Date().toISOString(),
  });
}
const cmdHash = (cmd) => kqv.ph(cmd);

async function post(path, body) {
  let res;
  try {
    res = await fetch(API + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch (err) {
    throw new Error("The node did not answer (" + CFG.node + ")");
  }
  const text = await res.text();
  if (!res.ok) throw new Error(`The node refused the request (${res.status}): ${text.slice(0, 300)}`);
  try { return JSON.parse(text); } catch (err) { throw new Error("The node sent an answer that is not JSON"); }
}

function errorText(result) {
  const e = result && result.error;
  if (!e) return "unknown error";
  return typeof e === "string" ? e : (e.message || JSON.stringify(e)).slice(0, 400);
}

/** Read-only call. Returns {ok, data, error, gas}. Nothing is sent to the chain. */
async function read(code, data = {}) {
  const cmd = JSON.stringify({
    networkId: CFG.network, payload: { exec: { data, code } }, signers: [],
    meta: { creationTime: Math.floor(Date.now() / 1000) - 30, ttl: 600, gasLimit: 150000, chainId: CFG.chain, gasPrice: 1e-8, sender: "" },
    nonce: "kqv-pilot-read:" + Date.now(),
  });
  const r = await post("/local?preflight=false&signatureVerification=false", { hash: cmdHash(cmd), sigs: [], cmd });
  const ok = r.result && r.result.status === "success";
  return { ok, data: ok ? r.result.data : null, error: ok ? null : errorText(r.result), gas: r.gas };
}
const num = (v) => (v && typeof v === "object" && "decimal" in v ? v.decimal : v && typeof v === "object" && "int" in v ? v.int : v);

/** Try a transaction on the node without sending it. Returns the gas it used. */
async function dryRun(code, data, caps) {
  const cmd = buildCmd(code, data, caps, 150000);
  const r = await post("/local?preflight=false&signatureVerification=false",
    { hash: cmdHash(cmd), sigs: [{ sig: "0".repeat(128) }], cmd });
  if (!r.result || r.result.status !== "success") throw new Error("The node's trial run failed: " + errorText(r.result));
  if (!Number.isInteger(r.gas) || r.gas <= 0) throw new Error("The node's trial run reported no gas figure");
  return { gas: r.gas, data: r.result.data };
}

// ---------------------------------------------------------------- wallet
function wallet() {
  const k = window.kadena;
  if (!k || !k.isKadena || typeof k.request !== "function") throw new Error("eckoWALLET was not found in this browser. Install or enable the extension, then reload the page.");
  return k;
}

async function walletSign(cmd) {
  const hash = cmdHash(cmd);
  const answer = await wallet().request({
    method: "kda_requestQuickSign",
    data: { networkId: CFG.network, commandSigDatas: [{ cmd, sigs: [{ pubKey: S.pub, sig: null }] }] },
  });
  if (!answer || answer.status !== "success") throw new Error("The wallet did not sign" + (answer && answer.message ? ": " + answer.message : " (rejected or closed)"));
  const list = answer.responses || answer.quickSignData;
  if (!Array.isArray(list) || list.length !== 1) throw new Error("The wallet's answer has an unexpected shape");
  const item = list[0], sd = item.commandSigData;
  if (!item.outcome || item.outcome.result !== "success") throw new Error("The wallet reported: " + JSON.stringify(item.outcome).slice(0, 200));
  if (!sd || sd.cmd !== cmd) throw new Error("The wallet returned a different transaction than the one shown. Nothing was sent.");
  if (item.outcome.hash !== hash) throw new Error("The wallet's transaction hash does not match. Nothing was sent.");
  const mine = (sd.sigs || []).filter((s) => s.pubKey === S.pub);
  if (mine.length !== 1 || !HEX128.test(mine[0].sig || "")) throw new Error("The wallet's answer has no signature for your key");
  return { hash, sigs: [{ sig: mine[0].sig }], cmd };
}

/** Trial run, wallet signature, full check on the node with the signature, send, wait. */
async function transact(stateId, label, code, data, caps) {
  state(stateId, `${label}: trying it on the node first…`);
  const trial = await dryRun(code, data, caps);
  const gasLimit = Math.min(150000, Math.ceil(trial.gas * 1.3) + 300);
  const maxFee = (gasLimit * CFG.gasPrice).toFixed(6);
  log(`${label}: trial run ok, gas ${trial.gas}. Gas limit ${gasLimit}, fee at most ${maxFee} KDA.`);
  state(stateId, `${label}: trial run used ${trial.gas} gas (fee at most ${maxFee} KDA). Confirm in eckoWALLET…`);
  const cmd = buildCmd(code, data, caps, gasLimit);
  const signed = await walletSign(cmd);
  state(stateId, `${label}: signed. Checking it on the node with your signature…`);
  const check = await post("/local?preflight=true", signed);
  const cr = check.preflightResult ? check.preflightResult.result : check.result;
  if (!cr || cr.status !== "success") throw new Error("The node's check of the signed transaction failed: " + errorText(cr) + ". Nothing was sent.");
  const sent = await post("/send", { cmds: [signed] });
  const rk = sent.requestKeys && sent.requestKeys[0];
  if (rk !== signed.hash) throw new Error("The node answered with an unexpected request key");
  log(`${label}: sent. Request key ${rk}`);
  link(stateId, `${label}: sent, waiting for a block (about 30 to 90 seconds)…`, rk);
  const started = Date.now();
  for (;;) {
    await sleep(CFG.poll || 5000);
    let polled = {};
    try { polled = await post("/poll", { requestKeys: [rk] }); } catch (err) { /* keep waiting */ }
    const r = polled[rk];
    if (r) {
      const height = r.metaData && r.metaData.blockHeight;
      if (r.result.status !== "success") {
        log(`${label}: FAILED in block ${height}, gas ${r.gas}: ${errorText(r.result)}`);
        const e = new Error(`${label} failed on chain in block ${height}: ${errorText(r.result)}`);
        e.requestKey = rk;
        throw e;
      }
      log(`${label}: mined in block ${height}, gas ${r.gas}.`);
      return { rk, height, gas: r.gas, data: r.result.data };
    }
    if (Date.now() - started > (CFG.ttl + 120) * 1000)
      throw new Error(`${label}: no result after ${CFG.ttl + 120} seconds. The transaction has expired and was not mined. Request key ${rk}`);
  }
}

// ---------------------------------------------------------------- one-time key record
// A one-time key must sign one message only. The signed request is written to this
// browser's database BEFORE anything is sent, add-only, so a reload or a second tab
// can only ever send the same request again.
const REFUSE = "This one-time key was already used for a different withdrawal in this browser. Signing again would expose the key. Nothing was signed.";
function recordKey(counter) { return [CFG.network, CFG.module, CFG.chain, S.vault.vaultId, counter].join("|"); }
function db() {
  return new Promise((resolve, reject) => {
    let req;
    try { req = indexedDB.open("kqv-pilot-signed", 1); } catch (err) { return reject(new Error("This browser cannot keep the one-time key record. Nothing was signed.")); }
    req.onupgradeneeded = () => req.result.createObjectStore("signed");
    req.onerror = () => reject(new Error("This browser cannot keep the one-time key record. Nothing was signed."));
    req.onsuccess = () => resolve(req.result);
  });
}
async function signedRecord(counter) {
  const d = await db();
  return new Promise((resolve, reject) => {
    const get = d.transaction("signed", "readonly").objectStore("signed").get(recordKey(counter));
    get.onsuccess = () => resolve(get.result || null);
    get.onerror = () => reject(new Error("Could not read the one-time key record. Nothing was signed."));
  });
}
async function addRecord(counter, request) {
  const d = await db();
  return new Promise((resolve, reject) => {
    const tx = d.transaction("signed", "readwrite");
    tx.objectStore("signed").add(request, recordKey(counter));
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(new Error(REFUSE));
    tx.onabort = () => reject(new Error(REFUSE));
  });
}
/** Returns the one signed request this browser will ever make for this key. */
async function signOnce(vault, counter, recipient, amount) {
  if (!navigator.locks || !navigator.locks.request) throw new Error("This browser cannot guard the one-time key (no Web Locks). Nothing was signed.");
  return navigator.locks.request("kqv-pilot-sign:" + recordKey(counter), async () => {
    const old = await signedRecord(counter);
    if (old) {
      if (old.recipient === recipient && old.amount === kqv.amountText(kqv.amountUnits(amount))) return { request: old, reused: true };
      throw new Error(REFUSE);
    }
    const request = vault.sign(counter, recipient, amount);
    await addRecord(counter, request);
    return { request, reused: false };
  });
}

// ---------------------------------------------------------------- chain state
/** null if no module has this name on the chain; otherwise what the module says about itself. */
async function deployment() {
  const exists = await read(`(describe-module "${CFG.module}")`);
  if (!exists.ok) {
    if (/^Cannot find module: /.test(exists.error || "")) return null;
    throw new Error("Could not check for the contract: " + exists.error);
  }
  const r = await read(`(${CFG.module}.deployment)`);
  if (!r.ok) throw new Error("A module with this name exists but is not this contract: " + r.error);
  return r.data;
}
function deploymentOk(d) {
  return d && d.network === CFG.network && d.module === CFG.module && d.domain === kqv.domainOf(CFG.network, CFG.module) && d.version === kqv.VERSION;
}
async function vaultOnChain() {
  if (!S.vault) return null;
  const r = await read(`(${CFG.module}.get-vault "${S.vault.vaultId}")`);
  if (!r.ok) return null;
  const b = await read(`(coin.get-balance "${r.data.account}")`);
  return { account: r.data.account, counter: Number(num(r.data.counter)), fingerprint: r.data.fingerprint, salt: r.data.salt, balance: b.ok ? String(num(b.data)) : null };
}
async function myBalance() {
  const r = await read(`(coin.details "${S.account}")`);
  if (!r.ok) return null;
  return { balance: String(num(r.data.balance)), guard: r.data.guard };
}
async function showVault() {
  const v = await vaultOnChain();
  if (!S.vault) { $("vaultstate").textContent = "–"; return null; }
  if (!v) { $("vaultstate").textContent = `Vault ${S.vault.vaultId}\nnot created on chain yet`; return null; }
  $("vaultstate").textContent =
    `Vault ${S.vault.vaultId}\nAccount ${v.account}\nBalance ${v.balance === null ? "0 (no coin account yet)" : v.balance} KDA\nWithdrawals done (next key number): ${v.counter}\nCurrent key fingerprint: ${v.fingerprint}`;
  return v;
}

let STAGE = 0; // 0 start, 1 connected, 2 deployed, 3 keys, 4 vault created, 5 funded
function refreshButtons() {
  enable(["deploy"], STAGE === 1);
  enable(["newphrase", "havephrase"], STAGE >= 2);
  enable(["create"], STAGE === 3);
  enable(["deposit"], STAGE >= 4);
  enable(["withdraw"], STAGE >= 5);
  enable(["replay"], STAGE >= 5 && !!S.lastWithdrawal);
  enable(["refresh"], !!S.vault);
  open("c2", STAGE >= 1); open("c3", STAGE >= 2); open("c4", STAGE >= 3); open("c5", STAGE >= 4); open("c6", STAGE >= 5);
  $("usephrase").disabled = !$("wrote").checked || !$("phrase").value.trim();
}

async function afterKeys() {
  const v = await showVault();
  if (!v) { STAGE = 3; state("s4", "Ready. The vault is not on chain yet."); return; }
  if (v.fingerprint !== S.vault.fingerprint(v.counter)) throw new Error("The vault on chain does not match this phrase's key number " + v.counter + ". Do not continue.");
  done("c4"); state("s4", `The vault is on chain. Next key number: ${v.counter}.`, "ok");
  STAGE = 4;
  if (v.balance !== null && Number(v.balance) > 0) { STAGE = 5; done("c5"); state("s5", `The vault holds ${v.balance} KDA.`, "ok"); state("s6", "Ready."); }
  else state("s5", "Ready. The vault is empty.");
}

// ---------------------------------------------------------------- steps
$("connect").onclick = () => guarded("s1", async () => {
  const k = wallet();
  const c = await k.request({ method: "kda_connect", networkId: CFG.network });
  if (!c || c.status !== "success") throw new Error("The wallet did not connect" + (c && c.message ? ": " + c.message : "") + ". Check that eckoWALLET is set to " + CFG.network + ".");
  let acct = c.account;
  if (!acct || !acct.account) {
    const a = await k.request({ method: "kda_requestAccount", networkId: CFG.network });
    acct = a && a.wallet;
  }
  if (!acct || !acct.account || !HEX64.test(acct.publicKey || "")) throw new Error("The wallet did not give an account and public key");
  if (acct.account !== "k:" + acct.publicKey) throw new Error("This pilot needs a plain k: account (the account name must be k: plus its own key)");
  S.account = acct.account; S.pub = acct.publicKey;
  const mine = await myBalance();
  if (!mine) throw new Error(`Account ${S.account} does not exist on chain ${CFG.chain}`);
  const g = mine.guard || {};
  if (!(g.pred === "keys-all" && Array.isArray(g.keys) && g.keys.length === 1 && g.keys[0] === S.pub))
    throw new Error("The account's guard on chain is not the single key the wallet reported");
  const anchor = await read('(hash "hello")');
  if (!anchor.ok || anchor.data !== kqv.PACT_HELLO) throw new Error("The node's hash function does not match this page's. Do not continue.");
  log(`Connected ${S.account}, balance ${mine.balance} KDA on chain ${CFG.chain}.`);
  state("s1", `Connected ${S.account}. Balance on chain ${CFG.chain}: ${mine.balance} KDA.`, "ok");
  done("c1"); STAGE = 1; $("wto").value = S.account;
  const d = await deployment();
  if (d) {
    if (!deploymentOk(d)) throw new Error("A contract with this name exists but reports " + JSON.stringify(d) + ". Do not continue.");
    done("c2"); STAGE = 2; state("s2", `Already deployed. It reports network ${d.network} and name ${d.module}.`, "ok"); state("s3", "Ready.");
    log("Contract already deployed: " + d.domain);
  } else state("s2", "Not deployed on this chain yet. Ready.");
});

$("deploy").onclick = () => guarded("s2", async () => {
  if (await deployment()) throw new Error("The contract is already deployed. Reload the page.");
  const res = await fetch("contract.pact");
  if (!res.ok) throw new Error("Could not load the contract file");
  const code = await res.text();
  if (!code.includes("(module quantum-vault-v2 GOVERNANCE")) throw new Error("The contract file is not the expected one");
  const t = await transact("s2", "Deploy", code, { ns: NS, network: CFG.network }, [{ name: "coin.GAS", args: [] }]);
  const d = await deployment();
  if (!deploymentOk(d)) throw new Error("Deployed, but the contract reports " + JSON.stringify(d) + ". Do not continue.");
  log("Contract reports: " + JSON.stringify(d));
  link("s2", `Deployed in block ${t.height}, gas ${t.gas}. It reports network ${d.network} and name ${d.module}.`, t.rk, "ok");
  done("c2"); STAGE = 2; state("s3", "Ready.");
});

async function words() {
  if (!S.words) {
    const res = await fetch("bip39_english.txt");
    S.words = await kqv.loadWordlist(await res.text());
  }
  return S.words;
}
$("newphrase").onclick = () => guarded("s3", async () => {
  $("phrase").value = await kqv.newPhrase(await words());
  $("phrase").className = "phrase"; $("wrote").checked = false; $("phrasebox").hidden = false;
  state("s3", "Write the 24 words down on paper, in order. Then tick the box and continue.");
});
$("havephrase").onclick = () => { $("phrase").value = ""; $("phrase").className = ""; $("wrote").checked = false; $("phrasebox").hidden = false; state("s3", "Type the 24 words of this vault's phrase."); };
$("wrote").onchange = refreshButtons; $("phrase").oninput = refreshButtons;
$("usephrase").onclick = () => guarded("s3", async () => {
  state("s3", "Deriving the keys…");
  await sleep(30);
  S.vault = await kqv.Vault.create(await words(), $("phrase").value, CFG.network, CFG.chain, CFG.module, 0);
  S.lastWithdrawal = null;
  log(`Vault id ${S.vault.vaultId} (keys derived for ${CFG.network}, chain ${CFG.chain}, ${CFG.module}).`);
  state("s3", `Keys ready. Vault id ${S.vault.vaultId}`, "ok"); done("c3");
  await afterKeys();
});

$("create").onclick = () => guarded("s4", async () => {
  const t = await transact("s4", "Create vault", `(${CFG.module}.create-vault "${S.vault.salt}" "${S.vault.fingerprint(0)}")`, {}, [{ name: "coin.GAS", args: [] }]);
  const v = await showVault();
  if (!v || v.fingerprint !== S.vault.fingerprint(0) || v.counter !== 0) throw new Error("Created, but the vault on chain is not what this page expects. Do not deposit.");
  link("s4", `Vault created in block ${t.height}, gas ${t.gas}.`, t.rk, "ok");
  done("c4"); STAGE = 4; state("s5", "Ready. The vault is empty.");
});

$("deposit").onclick = () => guarded("s5", async () => {
  const amount = $("damount").value.trim();
  if (!AMOUNT.test(amount) || Number(amount) <= 0) throw new Error("Type an amount like 5 or 0.5");
  const v = await vaultOnChain();
  if (!v) throw new Error("The vault is not on chain");
  if (v.fingerprint !== S.vault.fingerprint(v.counter)) throw new Error("The vault on chain does not match this phrase. Do not deposit.");
  const held = Number(v.balance || 0);
  if (held + Number(amount) > CFG.maxVault + 1e-9) throw new Error(`This pilot keeps at most ${CFG.maxVault} KDA in the vault (it holds ${held} now)`);
  // The amount is written as a decimal on purpose: a bare 5 would be read as an integer
  // and would not match the transfer the contract makes.
  const caps = [{ name: "coin.GAS", args: [] }, { name: "coin.TRANSFER", args: [S.account, v.account, { decimal: literal(amount) }] }];
  const t = await transact("s5", `Deposit ${amount} KDA`, `(${CFG.module}.deposit "${S.vault.vaultId}" "${S.account}" ${literal(amount)})`, {}, caps);
  const after = await showVault();
  link("s5", `Deposited ${amount} KDA in block ${t.height}, gas ${t.gas}. The vault holds ${after ? after.balance : "?"} KDA.`, t.rk, "ok");
  done("c5"); STAGE = 5; state("s6", "Ready.");
});

function withdrawTx(request, guard) {
  return {
    code: `(${CFG.module}.withdraw (read-string "vault-id") (read-string "recipient") (read-keyset "recipient-guard") (read-decimal "amount") (read-string "next-fingerprint") (read-msg "signature"))`,
    data: {
      "vault-id": request["vault-id"], recipient: request.recipient, "recipient-guard": guard,
      amount: { decimal: request.amount }, "next-fingerprint": request["next-fingerprint"], signature: request.signature,
    },
  };
}

$("withdraw").onclick = () => guarded("s6", async () => {
  const amount = $("wamount").value.trim(), recipient = $("wto").value.trim();
  if (!AMOUNT.test(amount) || Number(amount) <= 0) throw new Error("Type an amount like 1 or 0.5");
  if (!/^k:[0-9a-f]{64}$/.test(recipient)) throw new Error("The recipient must be a k: account (k: plus 64 lowercase hex characters)");
  const vault = S.vault;                       // fixed for this whole action
  const v = await vaultOnChain();
  if (!v) throw new Error("The vault is not on chain");
  const counter = v.counter;
  if (v.fingerprint !== vault.fingerprint(counter)) throw new Error("The vault on chain does not match this phrase's key number " + counter + ". Nothing was signed.");
  if (Number(v.balance || 0) < Number(amount)) throw new Error(`The vault holds ${v.balance || 0} KDA, less than ${amount}. Nothing was signed.`);
  const guard = { keys: [recipient.slice(2)], pred: "keys-all" };
  const there = await read(`(coin.details "${recipient}")`);
  if (there.ok) {
    const g = there.data.guard || {};
    if (!(g.pred === "keys-all" && Array.isArray(g.keys) && g.keys.length === 1 && g.keys[0] === recipient.slice(2)))
      throw new Error("That account exists with a different guard, so this withdrawal would fail. Nothing was signed.");
  }
  state("s6", `Signing withdrawal ${counter} with one-time key ${counter}…`);
  await sleep(30);
  const started = performance.now();
  const { request, reused } = await signOnce(vault, counter, recipient, amount);
  log(reused ? `One-time key ${counter}: the same request was signed before in this browser; sending that same request.`
             : `One-time key ${counter}: signed in ${Math.round(performance.now() - started)} ms (${request.signature.length} values, ${request.signature.join("").length * 3 / 4 | 0} bytes).`);
  const tx = withdrawTx(request, guard);
  const t = await transact("s6", `Withdraw ${request.amount} KDA (key ${counter})`, tx.code, tx.data, [{ name: "coin.GAS", args: [] }]);
  S.lastWithdrawal = { tx, counter };
  const after = await showVault();
  if (!after || after.counter !== counter + 1 || after.fingerprint !== vault.fingerprint(counter + 1)) throw new Error("Withdrawn, but the vault's next key on chain is not what this page expects.");
  link("s6", `Withdrew ${request.amount} KDA with one-time key ${counter} in block ${t.height}, gas ${t.gas}. The vault moved to key ${counter + 1} and holds ${after.balance} KDA.`, t.rk, "ok");
  done("c6");
});

$("replay").onclick = () => guarded("s6", async () => {
  const { tx, counter } = S.lastWithdrawal;
  state("s6", "Asking the node to try the used signature again (nothing is sent)…");
  let refused = null;
  try { await dryRun(tx.code, tx.data, [{ name: "coin.GAS", args: [] }]); } catch (err) { refused = err.message; }
  if (!refused) throw new Error("The node would ACCEPT the used signature again. This must not happen. Stop and report it.");
  log(`Replay check: the signature of withdrawal ${counter} is refused now: ${refused}`);
  state("s6", `Good: the used signature of withdrawal ${counter} is refused now. ${refused}`, "ok");
});

$("refresh").onclick = () => guarded("s6", async () => { await showVault(); });
$("copylog").onclick = async () => { try { await navigator.clipboard.writeText($("log").textContent); $("copylog").textContent = "Copied"; } catch (err) { $("copylog").textContent = "Select the text and copy it"; } };

$("where").textContent = `Network ${CFG.network} · chain ${CFG.chain} · contract ${CFG.module} · node ${CFG.node.replace(/^https?:\/\//, "")}`;
$("modname").textContent = CFG.module;
$("cap").textContent = String(CFG.maxVault);
log("Page loaded. Nothing has been sent.");
refreshButtons();
