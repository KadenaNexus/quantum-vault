// Kadena Quantum Vault devnet test page.
import * as kqv from "./kqv.js";

const $ = (id) => document.getElementById(id);
let words, info, vault, state, pendingRequest = null;

function log(text, kind = "") {
  const line = document.createElement("span");
  if (kind) line.className = kind;
  line.textContent = `${new Date().toLocaleTimeString()}  ${text}\n`;
  $("log").prepend(line);
}

async function api(path, body = {}) {
  const res = await fetch(`api/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const out = await res.json().catch(() => ({ error: "the server sent an unreadable answer" }));
  if (!res.ok) throw new Error(out.error || `request failed (${res.status})`);
  return out;
}

async function busy(button, label, work) {
  const old = button.textContent;
  button.disabled = true;
  button.textContent = label;
  try { await work(); }
  catch (err) { log(err.message, "bad"); }
  finally { button.textContent = old; button.disabled = false; show(); }
}

// ---- signature anatomy: the 67 hash chains, drawn from the real signature ----
const CELLS = [];
function buildChains() {
  for (let i = 0; i < kqv.CHAINS; i++) {
    const cell = document.createElement("div");
    cell.className = i >= 64 ? "cell sum" : "cell";
    cell.appendChild(document.createElement("span"));
    $("chains").appendChild(cell);
    CELLS.push(cell);
  }
}
function showSignature(request) {
  const ds = kqv.digits(request.digest);
  ds.forEach((d, i) => {
    CELLS[i].style.setProperty("--h", `${Math.round((d / 15) * 100)}%`);
    CELLS[i].firstChild.textContent = d.toString(16);
  });
  const walked = ds.reduce((a, d) => a + d, 0), left = ds.reduce((a, d) => a + (15 - d), 0);
  $("sig-tag").textContent = `one-time key ${request.counter}`;
  $("sig-digest").textContent = request.digest;
  $("sig-signer").textContent = `${walked} hash steps across 67 chains`;
  $("sig-verifier").textContent = `${left} hash steps, plus 2 for the digest and the fingerprint`;
  $("sig-next").textContent = request["next-fingerprint"];
  $("raw").textContent = JSON.stringify({
    code: `(${info.module}.withdraw vault-id recipient recipient-guard amount next-fingerprint signature)`,
    data: {
      "vault-id": request["vault-id"], recipient: request.recipient, amount: request.amount,
      "next-fingerprint": request["next-fingerprint"], signature: request.signature,
    },
  }, null, 1);
  $("sig-facts").hidden = $("raw-box").hidden = false;
}
function setHeight(height) { if (height !== null && height !== undefined) $("height").textContent = Number(height).toLocaleString("en-US"); }

function toUnits(text) { // like kqv.amountUnits, but zero is allowed
  const [whole, frac = ""] = String(text).split(".");
  return BigInt(whole) * 10n ** 12n + BigInt(frac.padEnd(12, "0").slice(0, 12));
}

// ---- one-time rule: a key may sign exactly one message, ever ----
// The record of what each key signed lives in this browser's IndexedDB, one entry per
// (vault, key number). An entry can only be ADDED: the database itself refuses a second
// entry for the same key, in any tab, so two tabs cannot both record a signature.
// (localStorage is not used: another tab can briefly read a stale copy of it.)
// If the record cannot be read or written, nothing is signed.
const recordKey = (counter) => `${info.network}|${info.module}|${info.chain}|${vault.vaultId}|${counter}`;
const REFUSE = "This browser's signing record cannot be used, so nothing will be signed here.";

function openRecords() {
  return new Promise((resolve, reject) => {
    let req;
    try { req = indexedDB.open("kqv-signed", 1); } catch (err) { return reject(new Error(REFUSE)); }
    req.onupgradeneeded = () => req.result.createObjectStore("signed");
    req.onsuccess = () => resolve(req.result);
    req.onerror = req.onblocked = () => reject(new Error(REFUSE));
  });
}
async function signedFor(counter) {
  const db = await openRecords();
  try {
    return await new Promise((resolve, reject) => {
      const get = db.transaction("signed", "readonly").objectStore("signed").get(recordKey(counter));
      get.onsuccess = () => resolve(get.result ?? null);
      get.onerror = () => reject(new Error(REFUSE));
    });
  } finally { db.close(); }
}
/** Add the record for this key. Resolves true if added, false if the key already has one. */
async function recordSigned(counter, request) {
  const db = await openRecords();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction("signed", "readwrite", { durability: "strict" });
      let exists = false;
      const add = tx.objectStore("signed").add(request, recordKey(counter));
      add.onerror = (event) => {
        if (add.error && add.error.name === "ConstraintError") { exists = true; event.preventDefault(); }
      };
      tx.oncomplete = () => resolve(!exists);
      tx.onerror = tx.onabort = () => (exists ? resolve(false) : reject(new Error(REFUSE)));
    });
  } finally { db.close(); }
}
// One tab at a time per vault, on top of the database rule.
async function withVaultLock(work) {
  if (!navigator.locks || !navigator.locks.request)
    throw new Error("This browser cannot lock the signing step between tabs, so nothing will be signed here.");
  return navigator.locks.request(`kqv-sign:${info.network}|${info.module}|${info.chain}|${vault.vaultId}`, work);
}

function show() {
  const open = !!vault, exists = !!(state && state.exists);
  $("vault-facts").hidden = !open;
  $("create").hidden = !open || exists;
  $("refresh").hidden = !open;
  $("deposit").disabled = !exists;
  $("withdraw").disabled = !exists;
  if (!open) return;
  $("v-id").textContent = vault.vaultId;
  $("v-balance").textContent = exists ? state.balance : "–";
  $("v-counter").textContent = exists ? `key ${state.counter} (${state.counter} withdrawal${state.counter === 1 ? "" : "s"} so far)` : "–";
  $("v-account").textContent = exists ? state.account : "created with the vault";
  $("v-fp").textContent = exists ? state.fingerprint : vault.fingerprint(0);
  $("vault-hint").textContent = exists ? "This vault is on the devnet." : "This vault is not on the devnet yet.";
  const pending = exists ? pendingRequest : null;
  $("pending").hidden = $("resend").hidden = !pending;
  if (pending) $("pending").textContent =
    `Key ${state.counter} has already signed a withdrawal of ${pending.amount} KDA to ${pending.recipient} that is not on chain yet. ` +
    "A one-time key must never sign a second, different message, so this page will only send that one again.";
}

async function refresh() {
  state = await api("vault", { vaultId: vault.vaultId });
  if (state.exists && (state.salt !== vault.salt || vault.fingerprint(state.counter) !== state.fingerprint))
    throw new Error("The vault on chain does not match this phrase's key for its current counter.");
  pendingRequest = null;
  if (state.exists) { try { pendingRequest = await signedFor(state.counter); } catch { pendingRequest = null; } }
  if (pendingRequest) showSignature(pendingRequest);
  show();
}

async function submit(request) {
  showSignature(request);
  log(`Sending withdrawal of ${request.amount} KDA (signature: 67 values, 2,144 bytes)…`);
  const res = await api("withdraw", {
    vaultId: request["vault-id"], recipient: request.recipient, amount: request.amount,
    nextFingerprint: request["next-fingerprint"], signature: request.signature,
  });
  if (!res.ok) throw new Error(`The chain refused it: ${res.result}`);
  setHeight(res.block);
  log(`Withdrawn. Block ${res.block}, gas ${res.gas}, transaction ${res.bytes} bytes. Request key ${res.requestKey}.`, "ok");
  await refresh();
}

// ------------------------------------------------------------- buttons

function showTheme() {
  $("theme").textContent = document.documentElement.getAttribute("data-theme") === "light" ? "Dark mode" : "Light mode";
}
$("theme").onclick = () => {
  const next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", next);
  try { localStorage.setItem("kqv-theme", next); } catch {}
  showTheme();
};
showTheme();

$("new-phrase").onclick = async () => {
  $("phrase").value = await kqv.newPhrase(words);
  log("New test phrase made in this browser. Keep it if you want to reopen this vault.");
};

$("open").onclick = () => busy($("open"), "Deriving keys…", async () => {
  vault = null; state = null;
  const v = await kqv.Vault.create(words, $("phrase").value, info.network, info.chain, info.module);
  vault = v;
  log(`Vault ${v.vaultId} derived from the phrase.`);
  await refresh();
});

$("refresh").onclick = () => busy($("refresh"), "Reading…", refresh);

$("create").onclick = () => busy($("create"), "Creating…", async () => {
  const res = await api("create", { salt: vault.salt, fingerprint: vault.fingerprint(0) });
  if (!res.ok) throw new Error(`The chain refused it: ${res.result}`);
  log(`Vault created. Block ${res.block}, gas ${res.gas}.`, "ok");
  await refresh();
});

$("deposit").onclick = () => busy($("deposit"), "Depositing…", async () => {
  const amount = $("dep-amount").value.trim();
  kqv.amountUnits(amount);
  const res = await api("deposit", { vaultId: vault.vaultId, amount });
  if (!res.ok) throw new Error(`The chain refused it: ${res.result}`);
  log(`Deposited ${amount} KDA. Block ${res.block}, gas ${res.gas}.`, "ok");
  await refresh();
});

$("test-recipient").onclick = () => {
  const key = crypto.getRandomValues(new Uint8Array(32));
  $("w-recipient").value = "k:" + Array.from(key, (b) => b.toString(16).padStart(2, "0")).join("");
  log("Filled in a throwaway test recipient (nobody holds its key).");
};

$("withdraw").onclick = () => busy($("withdraw"), "Signing…", async () => {
  await refresh(); // the current key number comes from the chain
  if (await signedFor(state.counter)) throw new Error("This key has already signed a withdrawal. Send that one again instead.");
  const recipient = $("w-recipient").value.trim(), amount = $("w-amount").value.trim();
  if (kqv.amountUnits(amount) > toUnits(state.balance)) throw new Error("The vault does not hold that much.");
  if (recipient === state.account) throw new Error("A vault cannot pay itself.");
  // Checked BEFORE signing: the recipient is inside the signed message, so a name the chain
  // cannot pay would use up this key for nothing. Anything but a clear "payable" stops here.
  const target = await api("recipient", { recipient });
  if (target.payable !== true) throw new Error("That account exists with a different guard than its name stands for. Not signing.");
  const counter = state.counter;
  const request = await withVaultLock(async () => {
    if (await signedFor(counter)) throw new Error("This key has already signed a withdrawal (in another tab). Send that one again instead.");
    const t0 = performance.now();
    const signed = vault.sign(counter, recipient, amount);
    // The signature leaves this function only if the database accepted it as the one record for this key.
    if (!(await recordSigned(counter, signed))) throw new Error("This key has already signed a withdrawal (in another tab). Send that one again instead.");
    log(`Signed with one-time key ${counter} in ${Math.round(performance.now() - t0)} ms. Next key: ${signed["next-fingerprint"]}.`);
    return signed;
  });
  await submit(request);
});

$("resend").onclick = () => busy($("resend"), "Sending…", async () => {
  await refresh();
  const request = await signedFor(state.counter);
  if (request) await submit(request);
});

// ---------------------------------------------------------------- start

(async () => {
  buildChains();
  try {
    if (kqv.ph("hello") !== kqv.PACT_HELLO) throw new Error("hash self-test failed in this browser");
    words = await kqv.loadWordlist(await (await fetch("bip39_english.txt")).text());
    info = await api("info");
    $("spec-module").textContent = info.module;
    $("spec-net").textContent = `${info.network} / chain ${info.chain}`;
    setHeight(info.blockHeight);
    setInterval(async () => { try { setHeight((await api("info")).blockHeight); } catch {} }, 20000);
    $("max-dep").textContent = info.maxDeposit;
    $("log").textContent = "";
    log(`Ready. Devnet block ${info.blockHeight}. Hash self-test passed.`, "ok");
  } catch (err) {
    $("log").textContent = "";
    log(`Could not start: ${err.message}`, "bad");
    for (const b of document.querySelectorAll("main button")) b.disabled = true;
  }
})();
