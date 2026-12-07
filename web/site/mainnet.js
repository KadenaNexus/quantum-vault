// Shows the live balance and key number of the Kadena Nexus vault on mainnet, drawn over the
// vault picture. The gateway reads mainnet; this file only asks the gateway once a minute.
// If no answer comes, the figures written in the page stay, with their date.
const $ = (id) => document.getElementById(id);

function kda(text) {
  const [whole, part = ""] = text.split(".");
  const cut = part.slice(0, 2).replace(/0+$/, "");
  return whole.replace(/\B(?=(\d{3})+$)/g, ",") + (cut ? "." + cut : "");
}

async function refresh() {
  try {
    const res = await fetch("api/mainnet", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    const v = await res.json();
    if (!res.ok || typeof v.balance !== "string" || !/^\d+(\.\d+)?$/.test(v.balance)) return;
    const shown = kda(v.balance);
    $("mn-balance").textContent = shown;
    $("mn-balance").setAttribute("font-size", shown.length <= 5 ? "62" : shown.length <= 7 ? "48" : "38");
    if (Number.isInteger(v.keyNumber)) $("mn-key").textContent = `number ${v.keyNumber}, never used`;
    const when = new Date(v.readAt * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    $("mn-live").textContent = v.stale
      ? `${shown} KDA at mainnet block ${v.blockHeight.toLocaleString("en-US")}, read at ${when}. The mainnet node did not answer just now.`
      : `Live from mainnet: ${shown} KDA at block ${v.blockHeight.toLocaleString("en-US")}, read at ${when}. Updates every minute.`;
    $("mn-live").classList.toggle("mn-on", !v.stale);
  } catch { /* keep what the page shows */ }
}

refresh();
setInterval(refresh, 60000);
