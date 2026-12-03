// Renders cached data immediately (feels instant), then refreshes from the server.
const $ = (id) => document.getElementById(id);
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
};

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { "Authorization": "Bearer " + (store.get("token") || ""), "Content-Type": "application/json", ...(opts.headers || {}) },
  });
  if (res.status === 401) { askToken(); throw new Error("unauthorized"); }
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
  return res.json();
}

function askToken() {
  const dlg = $("login");
  if (!dlg.open) dlg.showModal();
}
$("loginForm").addEventListener("submit", () => {
  store.set("token", $("tokenInput").value.trim());
  setTimeout(refresh, 0);
});

function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 90) return "just now";
  if (s < 5400) return Math.round(s / 60) + " min ago";
  if (s < 129600) return Math.round(s / 3600) + " h ago";
  return Math.round(s / 86400) + " d ago";
}

let assistantName = store.get("assistantName") || "Bruce";
function applyAssistantName(name) {
  assistantName = name || "Bruce";
  store.set("assistantName", assistantName);
  $("tab-chat").textContent = assistantName;
  $("chat-input").placeholder = `Message ${assistantName}`;
  if (!$("view-chat").hidden) $("title").textContent = assistantName;
}

function renderStatus(st) {
  if (st.assistant_name) applyAssistantName(st.assistant_name);
  const mode = $("mode");
  mode.textContent = st.dry_run_default ? "Preview mode" : "Live";
  mode.classList.toggle("live", !st.dry_run_default);
  $("real").disabled = st.dry_run_default;
  const n = $("notice");
  n.hidden = !st.dry_run_default;
  n.textContent = st.dry_run_default
    ? "Safety: the server is in preview mode, so nothing is trashed. Set TRIAGE_DRY_RUN=false on the Mac mini to go live."
    : "";
  const r = st.last_run;
  $("summary").innerHTML = r
    ? `Last run <strong>${ago(r.finished_at || r.started_at)}</strong> · examined <strong>${r.examined}</strong> · ` +
      `${r.dry_run ? "would trash" : "trashed"} <strong>${r.trashed}</strong>` +
      (r.error ? ` · <span style="color:var(--danger)">error</span>` : "") +
      (st.schedule ? ` · nightly at ${esc(st.schedule)}` : "")
    : "No runs yet. Tap Preview run to see what it would do.";
}

function renderActions(rows) {
  const ul = $("actions");
  if (!rows.length) { ul.innerHTML = '<li class="empty">Nothing yet.</li>'; return; }
  ul.innerHTML = rows.map((a) => {
    const canUndo = a.action === "trash" && !a.dry_run && !a.undone;
    return `<li>
      <div class="subject">${esc(a.subject || "(no subject)")}</div>
      <div class="meta">${esc(a.sender)}</div>
      <div class="meta"><span class="tag ${esc(a.action)}">${a.dry_run ? "would " : ""}${esc(a.action)}${a.undone ? " (restored)" : ""}</span> · ${esc(a.reason)}</div>
      ${canUndo ? `<button class="undo secondary" data-id="${a.id}">Restore</button>` : ""}
    </li>`;
  }).join("");
}

async function refresh() {
  try {
    const [st, rows] = await Promise.all([api("/api/status"), api("/api/actions?limit=60")]);
    store.set("cache", JSON.stringify({ st, rows }));
    renderStatus(st); renderActions(rows);
  } catch (e) {
    if (e.message !== "unauthorized") $("summary").textContent = "Can't reach your Mac mini. Is Tailscale on?";
  }
}

async function run(dry) {
  const btns = [$("dry"), $("real")];
  btns.forEach((b) => (b.disabled = true));
  $("summary").textContent = dry ? "Previewing…" : "Running…";
  try { await api("/api/triage/run", { method: "POST", body: JSON.stringify({ dry_run: dry }) }); }
  catch (e) { $("summary").textContent = "Run failed: " + e.message; }
  await refresh();
  $("dry").disabled = false;
}

$("dry").addEventListener("click", () => run(true));
$("real").addEventListener("click", () => {
  if (confirm("Trash promotions from senders you've never engaged with? You can restore any of them.")) run(false);
});
$("actions").addEventListener("click", async (ev) => {
  const btn = ev.target.closest(".undo");
  if (!btn) return;
  btn.disabled = true;
  try { await api(`/api/actions/${btn.dataset.id}/undo`, { method: "POST" }); } catch (e) { alert(e.message); }
  refresh();
});

// ---- Chief-of-Staff briefing ------------------------------------------------------------
// A tiny, safe Markdown subset: everything is escaped first; only http(s) links become <a>.
function inline(text) {
  return esc(text)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
}

function mdToHtml(md) {
  const out = [];
  let list = false, open = false;
  const closeList = () => { if (list) { out.push("</ul>"); list = false; } };
  const closeSec = () => { closeList(); if (open) { out.push("</div>"); open = false; } };
  for (const raw of md.split("\n")) {
    const line = raw.trim();
    if (!line) { closeList(); continue; }
    const h = line.match(/^#{1,3}\s+(.*)$/);
    const li = line.match(/^(?:[-*•]|\d+\.)\s+(.*)$/);
    if (h) { closeSec(); out.push(`<h3>${inline(h[1])}</h3><div class="sec">`); open = true; }
    else if (li) { if (!open) { out.push('<div class="sec">'); open = true; } if (!list) { out.push("<ul>"); list = true; } out.push(`<li>${inline(li[1])}</li>`); }
    else { closeList(); if (!open) { out.push('<div class="sec">'); open = true; } out.push(`<p>${inline(line)}</p>`); }
  }
  closeSec();
  return out.join("");
}

let morningTimer = null;
function renderMorning(res) {
  const b = res.briefing;
  $("mstatus").innerHTML = res.running
    ? "Researching and writing your briefing… this takes a few minutes."
    : b ? `Briefing from <strong>${ago(b.created_at)}</strong>${res.schedule ? ` · daily at ${esc(res.schedule)}` : ""}`
      : "No briefing yet. Tap Refresh briefing.";
  const note = res.error ? "Last attempt failed: " + res.error : (b && b.note) || "";
  $("mnote").hidden = !note;
  $("mnote").textContent = note;
  $("mrefresh").disabled = !!res.running;
  $("mbody").innerHTML = b ? mdToHtml(b.markdown) : "";
  const sources = (b && b.sources) || [];
  $("msources").hidden = !sources.length;
  $("msourcelist").innerHTML = sources.map((x) =>
    `<li><a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.title)}</a></li>`).join("");
}

async function loadMorning() {
  try {
    const res = await api("/api/morning");
    store.set("mcache", JSON.stringify(res));
    renderMorning(res);
    clearTimeout(morningTimer);
    if (res.running) morningTimer = setTimeout(loadMorning, 5000);
  } catch (e) {
    if (e.message !== "unauthorized") $("mstatus").textContent = "Can't reach your Mac mini. Is Tailscale on?";
  }
}

$("mrefresh").addEventListener("click", async () => {
  $("mrefresh").disabled = true;
  try { await api("/api/morning/run", { method: "POST" }); } catch (e) { alert(e.message); }
  loadMorning();
});

// ---- Budget (all data stays on the Mac mini) ----------------------------------------------
const usd = (n, cents) => (n == null ? "—" : Number(n).toLocaleString("en-US",
  { style: "currency", currency: "USD", maximumFractionDigits: cents ? 2 : 0, minimumFractionDigits: cents ? 2 : 0 }));
let budgetData = null;

function categoryOptions(selected) {
  const names = (budgetData ? budgetData.category_names : []).concat(["Income", "Transfer"]);
  return names.map((c) => `<option ${c === selected ? "selected" : ""}>${esc(c)}</option>`).join("");
}

function goalHtml(g) {
  if (!g) {
    return `<div class="summary">Set your target home price to see if you're on track.</div>
      <div class="row"><button id="opengoal">Set target price</button></div>`;
  }
  const verdict = g.on_track == null
    ? `<div class="verdict">Pick your house savings account(s) below to see your monthly pace.</div>`
    : g.on_track
      ? `<div class="verdict good">On track: saving about ${usd(g.saving_per_month)}/mo; you need ${usd(g.needed_per_month)}/mo.</div>`
      : `<div class="verdict bad">Behind by about ${usd(g.gap_per_month)}/mo. Saving ${usd(g.saving_per_month)}/mo; you need ${usd(g.needed_per_month)}/mo.</div>`;
  return `<div class="kind meta">Down payment + closing by ${esc(new Date(g.target_date + "T12:00").toLocaleDateString([], { month: "long", year: "numeric" }))}</div>
    <div class="big">${usd(g.saved + g.borrow + g.sale_proceeds)} <span class="meta" style="font-size:16px;font-weight:500">of ${usd(g.goal)}</span></div>
    ${g.borrow || g.sale_proceeds ? `<div class="meta">Cash saved ${usd(g.saved)}${g.sale_proceeds ? ` + condo ${usd(g.sale_proceeds)}` : ""}${g.borrow ? ` + securities-backed loan ${usd(g.borrow)}${g.borrow_rate ? ` (≈${usd(g.borrow_monthly_interest)}/mo interest)` : ""}` : ""}</div>` : ""}
    <div class="bar ok"><span style="width:${Math.min(g.percent, 100)}%"></span></div>
    <div class="goal-grid">
      <div class="stat"><div class="label">Still needed</div><div class="val">${usd(g.remaining)}</div></div>
      <div class="stat"><div class="label">Per month</div><div class="val">${usd(g.needed_per_month)}</div></div>
      <div class="stat"><div class="label">Months left</div><div class="val">${esc(g.months_left)}</div></div>
      <div class="stat"><div class="label">Projected by then</div><div class="val">${usd(g.projected_at_target)}</div></div>
    </div>
    ${g.condo ? `<div class="meta">Condo: sale ${usd(g.condo.price)} − costs ${usd(g.condo.costs)} − mortgage ${usd(g.condo.loan)}${g.condo.loan_source === "connected account" ? " (updates daily)" : ""} = ${usd(g.condo.net)}</div>` : ""}
    ${verdict}
    <div class="meta" style="margin-top:6px">20% down ${usd(g.down_payment)} · closing ${usd(g.closing_costs)}${g.cushion ? " · cushion " + usd(g.cushion) : ""}</div>`;
}

function renderBudget(d) {
  budgetData = d;
  const note = d.error ? "Sync failed: " + d.error
    : (!d.accounts.length ? "No accounts yet. Connect your banks on the Mac mini (python -m app.secrets set-simplefin), then tap Sync, or import a card CSV below." : "");
  $("bnote").hidden = !note;
  $("bnote").textContent = note;
  $("goal").innerHTML = goalHtml(d.goal);
  const og = $("opengoal");
  if (og) og.onclick = () => { $("goalsettings").open = true; $("gprice").focus(); };

  renderSubs(d.subscriptions);
  const hot = d.cuts.running_hot;
  $("cuts-wrap").hidden = !hot.length;
  const times = (n) => (n === 1 ? "1 charge" : `${n} charges`);
  const driver = (x) => x.new
    ? `<li><b>${esc(x.merchant)}</b>: ${usd(x.spent)} so far (${times(x.count)}), new this month</li>`
    : `<li><b>${esc(x.merchant)}</b>: ${usd(x.spent)} so far (${times(x.count)}) vs. usually ${usd(x.usual)}/mo (about ${x.usual_count} charges)</li>`;
  $("cuts").innerHTML = `<ul class="list">${hot.map((h) => `<li>
      <div class="cut-row"><span class="subject">${esc(h.category)}</span><span class="amt">+${usd(h.over_by)}</span></div>
      <div class="meta">On pace for ${usd(h.projected)} vs. usual ${usd(h.usual)}</div>
      ${h.drivers && h.drivers.length ? `<div class="meta" style="margin-top:6px">What's driving it:</div><ul class="drivers">${h.drivers.map(driver).join("")}</ul>`
        : `<div class="meta">No single place stands out; it may even out by the end of the month.</div>`}
      ${h.largest ? `<div class="meta">Biggest charge: ${esc(h.largest.merchant)} ${usd(h.largest.amount, true)} on ${shortDate(h.largest.date)}</div>` : ""}</li>`).join("")}</ul>`;

  $("month-title").textContent = "This month · " + new Date(d.month + "-15").toLocaleDateString([], { month: "long" });
  $("cats").setAttribute("aria-label", `Spending this month with ${d.average_months}-month averages`);
  $("cats").innerHTML = d.categories.length ? d.categories.map((c) => `<li class="cat-row" data-cat="${esc(c.category)}">
      <div class="cat-head"><span class="subject">${esc(c.category)}</span>
        <span>${usd(c.spent)}${c.limit ? ` <span class="meta">/ ${usd(c.limit)}</span>` : ""}</span></div>
      ${c.average != null ? `<div class="meta">Avg ${usd(c.average)}/mo over ${d.average_months} mo</div>` : ""}
      ${c.limit ? `<div class="bar ${esc(c.status)}"><span style="width:${Math.min(c.percent, 100)}%"></span></div>` : ""}
      <div class="meta"><button class="link setlimit" data-cat="${esc(c.category)}">${c.limit ? "Change limit" : "Set a limit"}</button></div>
      <div class="txns" hidden></div></li>`).join("") : '<li class="empty">No spending yet this month.</li>';

  $("uncat-wrap").hidden = !d.uncategorized.length;
  $("uncat").innerHTML = d.uncategorized.map((m) => `<li><div class="acct-row"><span class="subject">${esc(m)}</span>
      <select class="recat" data-merchant="${esc(m)}"><option value="">Choose…</option>${categoryOptions("")}</select></div></li>`).join("");

  $("accts").innerHTML = d.accounts.length ? d.accounts.map((a) => `<li>
      <div class="acct-row"><span class="subject">${esc(a.name)}</span><span>${a.balance == null ? "" : usd(a.balance)}</span></div>
      <div class="meta">${esc(a.org)}${a.hidden ? " · hidden from budget" : ""}</div>
      <div class="acct-btns"><button class="toggle secondary ${a.is_house ? "on" : ""}" data-acct="${esc(a.id)}" data-flag="is_house">${a.is_house ? "House savings ✓" : "Count as house savings"}</button>
        <button class="toggle secondary ${a.is_condo_loan ? "on" : ""}" data-acct="${esc(a.id)}" data-flag="is_condo_loan">${a.is_condo_loan ? "Condo mortgage ✓" : "Condo mortgage"}</button>
        <button class="toggle secondary" data-acct="${esc(a.id)}" data-flag="hidden">${a.hidden ? "Show" : "Hide"}</button></div></li>`).join("")
    : '<li class="empty">No accounts connected yet.</li>';

  $("bsync").disabled = !!d.running;
  $("bsync").textContent = d.running ? "Syncing…" : "Sync banks now";
  $("bsyncinfo").textContent = (d.last_sync ? "Last synced " + ago(d.last_sync) + "." : "") +
    (d.sync_errors && d.sync_errors.length ? " Bank messages: " + d.sync_errors.join("; ") : "");

  const s = d.settings || {};
  if (document.activeElement.closest("#goalsettings") == null) {
    $("gprice").value = s.target_price || "";
    $("gdown").value = ((s.down_pct ?? 0.2) * 100).toString();
    $("gclose").value = ((s.closing_pct ?? 0.03) * 100).toString();
    $("gcush").value = s.cushion || "";
    $("gdate").value = s.target_date || "2027-05-01";
    $("gborrow").value = s.borrow_amount || "";
    $("gsale").value = s.sale_proceeds || "";
    $("gcprice").value = s.condo_price || "";
    $("gccost").value = s.condo_cost_pct != null ? +(s.condo_cost_pct * 100).toFixed(2) : "";
    $("gcloan").value = s.condo_loan_balance || "";
    const linked = d.accounts.some((a) => a.is_condo_loan);
    $("gcloan").disabled = linked;
    $("gcloanhint").textContent = linked ? "Using your connected mortgage balance (updates daily)."
      : "Or tap “Condo mortgage” on the loan under Accounts to keep this updated automatically.";
    $("gbrate").value = s.borrow_rate ? +(s.borrow_rate * 100).toFixed(3) : "";
  }
  if (d.running) setTimeout(loadBudget, 4000);
}

const CADENCE = { weekly: "wk", monthly: "mo", quarterly: "qtr", yearly: "yr" };
const shortDate = (iso) => new Date(iso + "T12:00").toLocaleDateString([], { month: "short", day: "numeric" });

function renderSubs(s) {
  $("subs-wrap").hidden = !s || (!s.items.length && !s.once.length);
  if (!s) return;
  const mark = (i, status, label) =>
    `<button class="toggle secondary subbtn ${i.status === status ? "on" : ""}" data-merchant="${esc(i.merchant)}" data-status="${status}">${label}</button>`;
  const head = `<div class="card subs-sum">
      <div class="cut-row"><span class="subject">${s.items.length} repeating charges</span><span class="amt">${usd(s.monthly_total)}/mo</span></div>
      <div class="meta">${usd(s.yearly_total)} a year${s.to_review ? ` · ${s.to_review} to review` : " · all reviewed"}</div>
      ${s.cancel_yearly ? `<div class="verdict good">Cancelling what you marked saves ${usd(s.cancel_yearly)}/yr${s.cancel_by_target ? ` (${usd(s.cancel_by_target)} more by your house date)` : ""}.</div>` : ""}
      <p class="meta" style="margin:8px 0 0">For each one, ask: did I use it in the last month? If not, mark it Cancel, then cancel it with the company. You'll see a warning here if it charges again.</p></div>`;
  const alerts = s.items.filter((i) => i.still_charging).map((i) =>
      `<p class="notice">${esc(i.merchant)} charged again on ${shortDate(i.last_charged)} after you marked it Cancel. Check it was really cancelled.</p>`).join("") +
    s.overlaps.map((o) => `<p class="notice">You pay for ${o.merchants.length} ${esc(o.group)} (${o.merchants.map(esc).join(", ")}): ${usd(o.yearly)}/yr together. Could you keep just one?</p>`).join("");
  const items = s.items.map((i) => `<li class="${i.status === "cancel" ? "sub-cancel" : ""}">
      <div class="cut-row"><span class="subject">${esc(i.merchant)}</span><span class="amt">${usd(i.amount, true)}/${CADENCE[i.cadence]}</span></div>
      <div class="meta">${esc(i.category)} · ${usd(i.yearly)}/yr · last ${shortDate(i.last_charged)}, next ~${shortDate(i.next_expected)}</div>
      ${i.previous_amount ? `<div class="meta warn-text">Price went up from ${usd(i.previous_amount, true)}</div>` : ""}
      <div class="acct-btns">${mark(i, "keep", "Keep")}${mark(i, "cancel", "Cancel")}${mark(i, "unsure", "Not sure")}</div></li>`).join("");
  const once = s.once.length ? `<h2>Charged once this year</h2>
      <p class="meta" style="margin:0 4px 8px">Subscriptions with a single charge so far: often a yearly plan or a free trial that turned paid.</p>
      <ul class="list">${s.once.map((o) => `<li><div class="cut-row"><span class="subject">${esc(o.merchant)}</span><span class="amt">${usd(o.amount, true)}</span></div>
      <div class="meta">Charged ${shortDate(o.charged)}</div></li>`).join("")}</ul>` : "";
  $("subs").innerHTML = head + alerts + (items ? `<ul class="list" style="margin-top:12px">${items}</ul>` : "") + once;
}

async function loadBudget() {
  try { renderBudget(await api("/api/budget")); }
  catch (e) { if (e.message !== "unauthorized") { $("bnote").hidden = false; $("bnote").textContent = "Can't load the budget: " + e.message; } }
}

async function budgetPost(path, body) {
  try { renderBudget(await api(path, { method: "POST", body: JSON.stringify(body) })); } catch (e) { alert(e.message); }
}

$("gsave").addEventListener("click", () => {
  const num = (id) => ($(id).value === "" ? null : Number($(id).value));
  budgetPost("/api/budget/settings", {
    target_price: num("gprice"), down_pct: num("gdown") / 100, closing_pct: num("gclose") / 100,
    cushion: num("gcush") ?? 0, target_date: $("gdate").value || null,
    borrow_amount: num("gborrow") ?? 0, borrow_rate: (num("gbrate") ?? 0) / 100,
    sale_proceeds: num("gsale") ?? 0,
    condo_price: num("gcprice") ?? 0, condo_cost_pct: (num("gccost") ?? 6) / 100,
    condo_loan_balance: num("gcloan") ?? 0,
  });
  $("goalsettings").open = false;
});

$("view-budget").addEventListener("click", async (ev) => {
  const t = ev.target;
  if (t.matches(".subbtn")) {
    const cur = budgetData.subscriptions.items.find((i) => i.merchant === t.dataset.merchant);
    budgetPost("/api/budget/subscription", {
      merchant: t.dataset.merchant, status: cur && cur.status === t.dataset.status ? null : t.dataset.status });
  } else if (t.matches(".toggle[data-acct]")) {
    const a = budgetData.accounts.find((x) => x.id === t.dataset.acct);
    budgetPost(`/api/budget/accounts/${encodeURIComponent(a.id)}`, { [t.dataset.flag]: !a[t.dataset.flag] });
  } else if (t.matches(".setlimit")) {
    const cur = budgetData.categories.find((c) => c.category === t.dataset.cat);
    const hint = cur && cur.average != null ? `\nYour average is ${usd(cur.average)}/mo. Suggested: ${usd(cur.suggested_limit)} (10% under).` : "";
    const v = prompt(`Monthly limit for ${t.dataset.cat} (leave empty to remove):${hint}`,
      cur && cur.limit ? cur.limit : (cur && cur.suggested_limit ? cur.suggested_limit : ""));
    if (v !== null) budgetPost("/api/budget/limits", { category: t.dataset.cat, monthly_limit: v === "" ? null : Number(v) });
  } else if (t.closest(".cat-row") && !t.closest("button") && !t.closest(".txns") && !t.closest("select")) {
    const row = t.closest(".cat-row"), box = row.querySelector(".txns");
    if (!box.hidden) { box.hidden = true; return; }
    try {
      const rows = await api(`/api/budget/transactions?month=${budgetData.month}&category=${encodeURIComponent(row.dataset.cat)}`);
      box.innerHTML = rows.map((r) => `<div class="txn"><span>${esc(r.date.slice(5))} ${esc(r.merchant)}</span><span>${usd(-r.amount, true)}</span></div>
        <div class="txn-cat"><select class="recat" data-merchant="${esc(r.merchant)}" aria-label="Category for ${esc(r.merchant)}">${categoryOptions(r.category)}</select></div>`).join("")
        || "<div>No transactions.</div>";
      box.hidden = false;
    } catch (e) { alert(e.message); }
  }
});
$("view-budget").addEventListener("change", (ev) => {
  if (ev.target.matches(".recat") && ev.target.value)
    budgetPost("/api/budget/merchant", { merchant: ev.target.dataset.merchant, category: ev.target.value });
});
$("bsync").addEventListener("click", async () => {
  try { await api("/api/budget/sync", { method: "POST" }); } catch (e) { alert(e.message); }
  loadBudget();
});
$("csvgo").addEventListener("click", async () => {
  const file = $("csvfile").files[0];
  if (!file) { alert("Choose a CSV file first."); return; }
  const text = await file.text();
  try {
    const res = await api("/api/budget/import", { method: "POST", body: JSON.stringify({ account_name: $("csvname").value || file.name, csv: text }) });
    alert(`Imported ${res.imported.new_transactions} new transactions.`);
    renderBudget(res);
  } catch (e) { alert("Import failed: " + e.message); }
});

// ---- Chat ---------------------------------------------------------------------------------
let chatBusy = false;

function fmtWhen(iso) {
  const d = new Date(iso);
  return d.toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function proposalHtml(p) {
  const pl = p.payload;
  let body, buttons;
  if (p.kind === "email") {
    body = `<div class="kind">Email${pl.reply_to_message_id ? " reply" : ""}</div>
      <div class="field">To <strong>${esc(pl.to.join(", "))}</strong></div>
      <div class="field">Subject <strong>${esc(pl.subject)}</strong></div>
      <div class="body">${esc(pl.body)}</div>
      ${pl.new_recipients && pl.new_recipients.length ? `<div class="warn">You've never emailed ${esc(pl.new_recipients.join(", "))}. Check the address.</div>` : ""}
      ${pl.scheduling_goal ? `<div class="field">After sending, ${esc(assistantName)} watches for the reply to schedule: <strong>${esc(pl.scheduling_goal)}</strong></div>` : ""}`;
    buttons = `<button class="act" data-id="${p.id}" data-mode="send">Send</button>
      <button class="act secondary" data-id="${p.id}" data-mode="draft">Save draft</button>
      <button class="rej secondary" data-id="${p.id}">Don't send</button>`;
  } else if (p.kind === "event_change") {
    const ch = pl.changes || {};
    body = `<div class="kind">Change calendar event</div>
      <div class="field"><strong>${esc(pl.current_title)}</strong> ${pl.current_when ? "· " + esc(pl.current_when) : ""}</div>
      ${ch.title ? `<div class="field">New title <strong>${esc(ch.title)}</strong></div>` : ""}
      ${ch.start ? `<div class="field">New time <strong>${esc(fmtWhen(ch.start))}${ch.end ? " – " + esc(fmtWhen(ch.end)) : ""}</strong></div>` : ""}
      ${ch.location ? `<div class="field">New place <strong>${esc(ch.location)}</strong></div>` : ""}
      ${pl.reason ? `<div class="body">${esc(pl.reason)}</div>` : ""}`;
    buttons = `<button class="act" data-id="${p.id}" data-mode="send">Update event</button>
      <button class="rej secondary" data-id="${p.id}">Skip</button>`;
  } else if (p.kind === "event_removal") {
    body = `<div class="kind">Remove calendar event</div>
      <div class="field"><strong>${esc(pl.title)}</strong> ${pl.when ? "· " + esc(pl.when) : ""}</div>
      ${pl.reason ? `<div class="body">${esc(pl.reason)}</div>` : ""}`;
    buttons = `<button class="act danger" data-id="${p.id}" data-mode="send">Remove</button>
      <button class="rej secondary" data-id="${p.id}">Keep it</button>`;
  } else if (p.kind === "meal_plan") {
    const dinners = (pl.dinners || []).map((d) => `<div class="meal">
        <div class="field"><strong>${esc(d.night)}${d.slow_cooker ? " · slow cooker" : ""}: ${esc(d.title)}</strong></div>
        ${d.protein ? `<div class="meta">${esc(d.protein)}</div>` : ""}
        ${d.description ? `<div class="field">${esc(d.description)}</div>` : ""}
        ${d.toddler_note ? `<div class="field">Pierce: ${esc(d.toddler_note)}</div>` : ""}
        ${(d.ingredients || []).length || (d.steps || []).length ? `<details class="more"><summary>Recipe</summary>
          <ul>${(d.ingredients || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
          <ol>${(d.steps || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ol></details>` : ""}
      </div>`).join("");
    const bySection = {};
    for (const g of pl.groceries || []) (bySection[g.section] = bySection[g.section] || []).push(g.item);
    const groceries = Object.entries(bySection).map(([sec, items]) =>
      `<div class="field"><strong>${esc(sec)}:</strong> ${esc(items.join(", "))}</div>`).join("");
    body = `<div class="kind">Next week's dinners</div>${dinners}
      ${groceries ? `<details class="more"><summary>Grocery list (${(pl.groceries || []).length})</summary>${groceries}</details>` : ""}
      ${p.status === "pending" ? `<div class="meta">To swap a dinner, just tell ${esc(assistantName)} below.</div>` : ""}`;
    buttons = `<button class="act" data-id="${p.id}" data-mode="send">Approve</button>
      <button class="rej secondary" data-id="${p.id}">Skip this week</button>`;
  } else if (p.kind === "task") {
    body = `<div class="kind">Todoist task · ${esc(pl.person)}</div>
      <div class="field"><strong>${esc(pl.content)}</strong></div>
      ${pl.due ? `<div class="field">Due ${esc(pl.due)}</div>` : ""}`;
    buttons = `<button class="act" data-id="${p.id}" data-mode="send">Add task</button>
      <button class="rej secondary" data-id="${p.id}">Skip</button>`;
  } else {
    body = `<div class="kind">Calendar event${pl.calendar === "Family" ? " · Family" : ""}</div>
      <div class="field"><strong>${esc(pl.title)}</strong></div>
      <div class="field">${esc(pl.when || fmtWhen(pl.start) + " – " + fmtWhen(pl.end))}</div>
      ${pl.location ? `<div class="field">${esc(pl.location)}</div>` : ""}
      ${pl.attendees && pl.attendees.length ? `<div class="warn">Invites will be emailed to ${esc(pl.attendees.join(", "))}</div>` : ""}
      ${pl.description ? `<div class="body">${esc(pl.description)}</div>` : ""}`;
    buttons = `<button class="act" data-id="${p.id}" data-mode="send">Add to calendar</button>
      <button class="rej secondary" data-id="${p.id}">Skip</button>`;
  }
  const states = { done: "Done", rejected: "Skipped", failed: "Failed", working: "Working…" };
  const footer = p.status === "pending"
    ? `<div class="row">${buttons}</div>`
    : `<div class="state ${esc(p.status)}">${states[p.status] || esc(p.status)}${p.result ? " · " + esc(p.result) : ""}</div>`;
  return `<div class="proposal">${body}${footer}</div>`;
}

function renderChat(data, typing) {
  const setup = data.setup || "";
  $("chat-setup").hidden = !setup;
  $("chat-setup").textContent = setup;
  const items = data.items || [];
  let html = items.map((i) =>
    i.type === "proposal" ? proposalHtml(i) : `<div class="bubble ${i.type}">${esc(i.text)}</div>`).join("");
  if (typing) html += `<div class="bubble user">${esc(typing)}</div><div class="bubble assistant typing">Thinking…</div>`;
  if (!html) html = '<div class="chat-empty">Try “What’s on my calendar tomorrow?” or “Book a dentist cleaning in the next two weeks, mornings only.”</div>';
  $("chat-log").innerHTML = html;
  window.scrollTo(0, document.body.scrollHeight);
}

let chatCache = { items: [] };
function markChatSeen(data) {
  if (data && data.latest_id != null) store.set("chatSeen", String(data.latest_id));
  $("tab-chat").classList.remove("dot");
}
async function loadChat() {
  try {
    chatCache = await api("/api/chat");
    renderChat(chatCache);
    markChatSeen(chatCache);
  } catch (e) { /* shown elsewhere */ }
}
async function checkForUpdates() {
  try {
    const data = await api("/api/chat");
    if ($("view-chat").hidden) {
      const seen = Number(store.get("chatSeen") || 0);
      $("tab-chat").classList.toggle("dot", (data.latest_id || 0) > seen);
    } else if ((data.latest_id || 0) !== (chatCache.latest_id || 0) && !chatBusy) {
      chatCache = data; renderChat(chatCache); markChatSeen(chatCache);
    }
  } catch (e) { /* offline; try again later */ }
}
setInterval(checkForUpdates, 60000);

async function sendChat(text) {
  if (chatBusy || !text.trim()) return;
  chatBusy = true;
  $("chat-send").disabled = true;
  renderChat(chatCache, text);
  try {
    chatCache = await api("/api/chat", { method: "POST", body: JSON.stringify({ text }) });
    if (chatCache.blocked) alert(chatCache.reply);
    renderChat(chatCache);
    markChatSeen(chatCache);
  } catch (e) {
    renderChat(chatCache);
    $("chat-input").value = text;   // don't lose what you typed
    alert(e.message);
  } finally {
    chatBusy = false;
    $("chat-send").disabled = false;
  }
}

$("composer").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const text = $("chat-input").value;
  $("chat-input").value = "";
  $("chat-input").style.height = "";
  sendChat(text);
});
$("chat-input").addEventListener("input", (ev) => {
  ev.target.style.height = "auto";
  ev.target.style.height = Math.min(ev.target.scrollHeight, 140) + "px";
});
$("calcheck").addEventListener("click", async (ev) => {
  ev.target.disabled = true;
  ev.target.textContent = "Checking…";
  try { await api("/api/calendar-check/run", { method: "POST" }); } catch (e) { alert(e.message); }
  // The check runs in the background; its cards arrive in this chat in a minute or two.
  setTimeout(() => { ev.target.disabled = false; ev.target.textContent = "Check calendar"; loadChat(); }, 90 * 1000);
});
$("newchat").addEventListener("click", async () => {
  try { chatCache = await api("/api/chat/new", { method: "POST" }); renderChat(chatCache); } catch (e) { alert(e.message); }
});
$("chat-log").addEventListener("click", async (ev) => {
  const btn = ev.target.closest("button.act, button.rej");
  if (!btn) return;
  btn.closest(".row").querySelectorAll("button").forEach((b) => (b.disabled = true));
  const id = btn.dataset.id;
  try {
    if (btn.classList.contains("rej")) await api(`/api/proposals/${id}/reject`, { method: "POST" });
    else await api(`/api/proposals/${id}/approve`, { method: "POST", body: JSON.stringify({ mode: btn.dataset.mode }) });
  } catch (e) { alert(e.message); }
  loadChat();
});

function showTab(name) {
  $("view-chat").hidden = name !== "chat";
  $("view-morning").hidden = name !== "morning";
  $("view-budget").hidden = name !== "budget";
  $("view-inbox").hidden = name !== "inbox";
  $("title").textContent = { chat: assistantName, morning: "Briefing", budget: "Budget", inbox: "Inbox" }[name];
  if (name === "chat") loadChat();
  if (name === "morning") loadMorning();
  if (name === "budget") loadBudget();
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  store.set("tab", name);
}
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));

// 1) paint from cache instantly, 2) refresh from the server.
try {
  const c = JSON.parse(store.get("cache") || "null");
  if (c) { renderStatus(c.st); renderActions(c.rows); }
} catch { /* ignore bad cache */ }
applyAssistantName(assistantName);
const savedTab = store.get("tab");
try {
  const mc = JSON.parse(store.get("mcache") || "null");
  if (mc) renderMorning(mc);
} catch { /* ignore bad cache */ }
// A tapped notification opens the app at /?tab=...; that wins over the last tab used.
const TABS = ["chat", "morning", "budget", "inbox"];
const linkTab = new URLSearchParams(location.search).get("tab");
if (linkTab) history.replaceState(null, "", "/");
showTab(TABS.includes(linkTab) ? linkTab : TABS.includes(savedTab) ? savedTab : "chat");
if (!store.get("token")) askToken();
refresh();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});

// --- notifications (iPhone: only in the Home Screen app, iOS 16.4+) ------------------------
const pushSupported = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

function keyBytes(b64) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

async function currentSubscription() {
  const reg = await navigator.serviceWorker.ready;
  return reg.pushManager.getSubscription();
}

async function syncPushButton() {
  const btn = $("pushbtn");
  if (!pushSupported) { btn.hidden = true; return; }
  let sub = null;
  try { sub = await currentSubscription(); } catch { /* not ready */ }
  if (sub && Notification.permission === "granted") {
    btn.hidden = true;
    // Re-send it quietly so the Mac mini always has this phone's current address.
    api("/api/push/subscribe", { method: "POST", body: JSON.stringify(sub.toJSON()) }).catch(() => {});
    return;
  }
  btn.hidden = Notification.permission === "denied";
}

$("pushbtn").addEventListener("click", async () => {
  try {
    const perm = await Notification.requestPermission();   // must come straight from the tap
    if (perm !== "granted") {
      alert("Notifications are off. To turn them on: Settings → Notifications → " + assistantName + ".");
      return syncPushButton();
    }
    const { public_key } = await api("/api/push/key");
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(public_key) });
    await api("/api/push/subscribe", { method: "POST", body: JSON.stringify(sub.toJSON()) });
    const { sent } = await api("/api/push/test", { method: "POST" });
    if (!sent) alert("Notifications are set up, but the test didn't go through. Try again in a minute.");
  } catch (e) {
    if (e.message !== "unauthorized") alert("Couldn't turn on notifications: " + e.message);
  }
  syncPushButton();
});

if (pushSupported) {
  navigator.serviceWorker.addEventListener("message", (e) => {
    if (e.data && e.data.type === "open-tab" && TABS.includes(e.data.tab)) showTab(e.data.tab);
  });
  syncPushButton();
}
