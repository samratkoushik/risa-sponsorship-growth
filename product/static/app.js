/* Sponsorship Command Center - front end (no framework). Every view re-reads the API, so any edit
   (task, bet, opportunity, payment, dataset upload, as-of date) flows straight into the analytics. */
const S = { tab: "overview", settings: null, session: localStorage.getItem("risa_session") || null, brands: [], bets: [] };
const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {}, ...opts,
    body: opts.body && !(opts.body instanceof FormData) ? JSON.stringify(opts.body) : opts.body });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || `Request failed (${r.status})`);
  return data;
}
function toast(msg, err) {
  const t = document.createElement("div"); t.className = "toast" + (err ? " err" : ""); t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), 3200);
}
const inr = (v) => v == null ? "—" : v >= 100000 ? `₹${(v / 100000).toFixed(v >= 1000000 ? 1 : 2)}L` : v >= 1000 ? `₹${(v / 1000).toFixed(1)}K` : `₹${Math.round(v)}`;
const pct = (v) => v == null ? "—" : `${Math.round(v * 100)}%`;
const fmt = (v, f) => v == null ? "No data" : f === "pct" ? pct(v) : f === "inr" ? inr(v) : f === "days" ? `${v} days` : String(v);
const STATUS = { scale: "Scale", change: "Change", stop: "Stop", nodata: "No data" };
const chip = (s) => `<span class="chip ${s}">${STATUS[s] || s}</span>`;
const day = (ts) => ts ? ts.slice(0, 10) : "";
const STAGES = ["prospecting", "contacted", "proposal_sent", "negotiating", "partner_confirmed", "lost", "withdrawn"];
const stageLabel = (s) => s.replace("_", " ");

/* ---------------- tooltip ---------------- */
const tip = $("#tip");
document.addEventListener("mousemove", (e) => {
  const t = e.target.closest("[data-tip]");
  if (!t) { tip.hidden = true; return; }
  tip.innerHTML = t.dataset.tip; tip.hidden = false;
  tip.style.left = Math.min(e.clientX + 14, innerWidth - 270) + "px"; tip.style.top = (e.clientY + 14) + "px";
});

/* ---------------- settings bar ---------------- */
async function loadSettings() {
  S.settings = await api("/api/settings");
  const ev = S.settings.event;
  $("#eventLine").textContent = `${ev.name} · festival ${day(ev.starts_at)} to ${day(ev.ends_at)} · synthetic dataset`;
  $("#asOf").value = day(S.settings.as_of);
  $("#simToggle").checked = S.settings.include_simulated;
  $("#aiStatus").textContent = S.settings.assistant_available ? `· ${S.settings.model}` : "· offline (no AI key on the server yet)";
}
$("#asOf").addEventListener("change", async (e) => {
  if (!e.target.value) return;
  await api("/api/settings", { method: "POST", body: { as_of: e.target.value } }); await loadSettings(); render();
});
$("#asOfReset").addEventListener("click", async () => {
  await api("/api/settings", { method: "POST", body: { as_of: S.settings.default_as_of } }); await loadSettings(); render();
});
$("#simToggle").addEventListener("change", async (e) => {
  const on = e.target.checked;
  if (on) {
    const pays = await api("/api/payments");
    if (!pays.some((p) => p.simulated)) {
      if (!confirm("No simulated payments exist yet. Generate a clearly flagged SIMULATED set for the signed cash deals?")) { e.target.checked = false; return; }
      await api("/api/payments/simulate", { method: "POST", body: {} });
    }
  }
  await api("/api/settings", { method: "POST", body: { include_simulated: on } }); await loadSettings(); render();
});
$("#tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-tab]"); if (!b) return;
  S.tab = b.dataset.tab; [...$("#tabs").children].forEach((x) => x.classList.toggle("on", x === b)); render();
});

function banner() {
  const s = S.settings;
  $("#banner").innerHTML = s.include_simulated
    ? `<div class="banner sim"><span class="tag sim">SIMULATED</span>Cash figures include demo payment records. They are not real bank receipts. Turn off “Simulated payments” to see real records only.</div>`
    : (s.as_of !== s.default_as_of ? `<div class="banner info">Viewing the data as of <b>${esc(s.as_of)}</b>. Records after this moment are hidden, so nothing later leaks into the view.</div>` : "");
}

async function render() {
  banner();
  const v = $("#view");
  try {
    if (S.tab === "overview") await renderOverview(v);
    if (S.tab === "plan") await renderPlan(v);
    if (S.tab === "pipeline") await renderPipeline(v);
    if (S.tab === "bets") await renderBets(v);
    if (S.tab === "tasks") await renderTasks(v);
    if (S.tab === "campaigns") await renderCampaigns(v);
    if (S.tab === "data") await renderData(v);
  } catch (err) { v.innerHTML = `<div class="card empty">Could not load: ${esc(err.message)}</div>`; }
}

/* ---------------- charts ---------------- */
function groupedBars(cats, series, { h = 230, fmtV = (x) => x } = {}) {
  // cats: [label]; series: [{name, color, values[]}] - one shared axis, thin bars, 2px gap, rounded data-end
  const W = 640, pad = { l: 34, r: 8, t: 14, b: 36 }, iw = W - pad.l - pad.r, ih = h - pad.t - pad.b;
  const max = Math.max(1, ...series.flatMap((s) => s.values)); const nice = niceMax(max);
  const gw = iw / cats.length, bw = Math.min(26, (gw * 0.62) / series.length);
  let g = "";
  for (let k = 0; k <= 4; k++) {
    const y = pad.t + ih - (ih * k) / 4;
    g += `<line x1="${pad.l}" x2="${W - pad.r}" y1="${y}" y2="${y}" stroke="#EEF0F4"/>`;
    g += `<text x="${pad.l - 6}" y="${y + 4}" font-size="10.5" text-anchor="end" fill="#8B94A7">${fmtV((nice * k) / 4)}</text>`;
  }
  cats.forEach((c, i) => {
    const x0 = pad.l + i * gw + (gw - bw * series.length - 2 * (series.length - 1)) / 2;
    series.forEach((s, j) => {
      const v = s.values[i], bh = (v / nice) * ih, x = x0 + j * (bw + 2), y = pad.t + ih - bh;
      g += `<path d="${roundTop(x, y, bw, bh)}" fill="${s.color}"/>`;
      g += `<rect x="${x - 3}" y="${pad.t}" width="${bw + 6}" height="${ih}" fill="transparent" data-tip="<b>${esc(s.name)}</b> · ${esc(c)}<br>${fmtV(v)}"/>`;
      if (v > 0 && series.length <= 2) g += `<text x="${x + bw / 2}" y="${y - 4}" font-size="10.5" text-anchor="middle" fill="#4A5468">${fmtV(v)}</text>`;
    });
    g += `<text x="${pad.l + i * gw + gw / 2}" y="${h - pad.b + 16}" font-size="11.5" text-anchor="middle" fill="#0B1324">${esc(c)}</text>`;
  });
  g += `<line x1="${pad.l}" x2="${W - pad.r}" y1="${pad.t + ih}" y2="${pad.t + ih}" stroke="#C9CFDB"/>`;
  return `<svg viewBox="0 0 ${W} ${h}" width="100%" role="img">${g}</svg>`;
}
function roundTop(x, y, w, h) {
  if (h <= 0) return "";
  const r = Math.min(4, h, w / 2);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}
function niceMax(v) { const p = 10 ** Math.floor(Math.log10(v)); const m = v / p; return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p; }
const legend = (items) => `<div class="legend">${items.map(([n, c]) => `<span><i style="background:${c}"></i>${esc(n)}</span>`).join("")}</div>`;

/* ---------------- overview ---------------- */
async function renderOverview(v) {
  const [o, tv, ch] = await Promise.all([api("/api/overview"), api("/api/targets"), api("/api/changes")]);
  const k = o.kpis, t = o.target, c = o.cash, f = o.funnel;
  const goal = t ? t.confirmed_goal : null;
  const cashV = c.status === "unknown" ? "Unknown" : inr(c.received_inr);
  v.innerHTML = `
  <div class="grid kpis">
    <div class="card kpi hero" data-tip="${esc(c.note)}"><div class="l">Cash collected by ${esc(day(o.as_of))} ${c.status === "simulated" ? '<span class="tag sim">SIMULATED</span>' : ""}</div>
      <div class="v">${cashV}</div><div class="n">${c.status === "unknown" ? "No payment records. Signed value is not cash." : "Plan: ₹11.3L base · ₹23.8L stretch"}</div></div>
    <div class="card kpi"><div class="l">Confirmed deals vs target</div><div class="v">${k.signed_deals}${goal ? ` <span class="muted" style="font-size:16px">/ ${goal}</span>` : ""}</div>
      <div class="bar"><i style="width:${goal ? Math.min(100, (k.signed_deals / goal) * 100) : 0}%"></i></div>
      <div class="n">${t ? esc(t.version) : "No target"} · ${k.signed_cash_deals} cash, ${k.signed_inkind_deals} in-kind</div></div>
    <div class="card kpi"><div class="l">Signed value (cash deals)</div><div class="v">${inr(k.signed_value_inr)}</div>
      <div class="n">Median deal ${inr(k.median_deal_inr)} · in-kind ${inr(k.inkind_value_inr_memo)} kept separate</div></div>
    <div class="card kpi"><div class="l">Open pipeline</div><div class="v">${inr(k.open_pipeline_value_inr)}</div>
      <div class="n">${k.open_opportunities} open opportunities (proposed value)</div></div>
    <div class="card kpi"><div class="l">Stale open deals</div><div class="v" style="color:${k.stale_open_deals ? "var(--bad)" : "inherit"}">${k.stale_open_deals}</div>
      <div class="n">14+ days in the same stage · ${o.days_to_festival != null ? `${o.days_to_festival} days to festival` : ""}</div></div>
  </div>
  <h2>Targets vs actuals vs projection</h2><p class="sub">Actual as of ${esc(o.as_of)}; projected = where the live pipeline lands by the festival (Plan &amp; projection tab explains the method).</p>
  <div class="grid tva">${tv.rows.map(tvCard).join("")}</div>
  <div class="card" style="margin-bottom:12px"><h2>What moved: last ${ch.days} days vs the ${ch.days} before</h2><p class="sub">${esc(ch.period)} compared with ${esc(ch.previous)}. Split shows warm / cold for the latest period.</p>
    <table><thead><tr><th>Metric</th><th class="num">Last ${ch.days} days</th><th class="num">Previous</th><th class="num">Change</th><th class="num">Warm</th><th class="num">Cold</th></tr></thead><tbody>
    ${ch.rows.map((r) => `<tr><td>${esc(r.metric)}</td><td class="num"><b>${r.last_period}</b></td><td class="num">${r.previous_period}</td>
      <td class="num"><span class="delta ${r.change > 0 ? "up" : r.change < 0 ? "down" : ""}">${r.change > 0 ? "+" : ""}${r.change}</span></td><td class="num">${r.last_period_warm}</td><td class="num">${r.last_period_cold}</td></tr>`).join("")}
    </tbody></table></div>
  <div class="grid two">
    <div class="card"><h2>Warm vs cold funnel</h2><p class="sub">Brands by first-touch channel; opportunities by originating campaign. As of ${esc(o.as_of)}.</p>
      ${legend([["Warm (introductions, form, creators)", "var(--series-1)"], ["Cold (email, LinkedIn, revival)", "var(--series-2)"]])}
      ${groupedBars(["Brands approached", "Had a meeting", "Opportunities", "Proposals", "Signed"],
        [{ name: "Warm", color: "var(--series-1)", values: [f.warm.brands_approached, f.warm.brands_with_meeting, f.warm.opportunities, f.warm.proposals, f.warm.signed] },
         { name: "Cold", color: "var(--series-2)", values: [f.cold.brands_approached, f.cold.brands_with_meeting, f.cold.opportunities, f.cold.proposals, f.cold.signed] }])}
      <p class="sub" style="margin:4px 0 0">Warm: ${f.warm.signed} of ${f.warm.opportunities} opportunities signed. Cold: ${f.cold.signed} of ${f.cold.opportunities}, ${f.cold.open} still open. Association, not proof of cause.</p></div>
    <div class="card"><h2>Weekly flow</h2><p class="sub">Opportunities created and deals confirmed per week.</p>
      ${legend([["Opportunities created", "var(--series-1)"], ["Deals confirmed", "var(--series-2)"]])}
      ${o.weekly.length ? groupedBars(o.weekly.map((w) => w.week.slice(5)), [
        { name: "Created", color: "var(--series-1)", values: o.weekly.map((w) => w.created) },
        { name: "Confirmed", color: "var(--series-2)", values: o.weekly.map((w) => w.signed) }]) : '<div class="empty">No opportunities yet as of this date.</div>'}
      <p class="sub" style="margin:4px 0 0">Median time from opportunity to signature: ${k.median_days_to_sign ?? "—"} days.</p></div>
  </div>
  <div class="card" style="margin-bottom:12px"><h2>Decision signals</h2><p class="sub">The seven weekly signals with the agreed scale / change / stop thresholds. “No data” means the records needed do not exist yet.</p>
    <table><thead><tr><th>Group</th><th>Signal</th><th class="num">Value</th><th>Status</th><th>What it shows</th><th>Rule</th></tr></thead><tbody>
    ${o.signals.map((s) => `<tr><td class="muted">${esc(s.group)}</td><td><b>${esc(s.signal)}</b>${s.simulated ? ' <span class="tag sim">SIM</span>' : ""}</td>
      <td class="num">${fmt(s.value, s.format)}</td><td>${chip(s.status)}</td><td class="muted">${esc(s.detail)}</td><td class="muted" style="font-size:12px">${esc(s.rule)}</td></tr>`).join("")}
    </tbody></table></div>
  <div class="grid three">
    <div class="card"><h2>Stalled warm brands · ${o.stalled_warm_brands.length}</h2><p class="sub">Warm first touch, meeting held, no opportunity. Bet 1 targets these.</p>
      <div class="list scroll">${o.stalled_warm_brands.map((b) => `<div class="it"><div class="grow"><b>${esc(b.brand_name)}</b><div class="muted" style="font-size:12px">${esc(b.first_campaign)} · first touch ${day(b.first_touch)}</div></div>
        <button class="ghost small" data-quicktask='${esc(JSON.stringify({ title: `Send standard 3-tier offer to ${b.brand_name}`, bet_id: 1, brand_id: b.brand_id, priority: "high" }))}'>+ Task</button></div>`).join("") || '<div class="empty">None</div>'}</div></div>
    <div class="card"><h2>Stale open deals · ${o.stale_deals.length}</h2><p class="sub">14+ days in the same stage: escalate at 14, move to nurture after 21.</p>
      <div class="list scroll">${o.stale_deals.map((d) => `<div class="it"><div class="grow"><b>${esc(d.brand_name)}</b> <span class="tag ${d.channel_group}">${d.channel_group}</span>
        <div class="muted" style="font-size:12px">${stageLabel(d.stage)} · ${d.days_in_stage} days · ${inr(d.proposed_value)}</div></div>${chip(d.days_in_stage > 21 ? "stop" : "change")}</div>`).join("") || '<div class="empty">None</div>'}</div></div>
    <div class="card"><h2>Duplicate outreach · ${o.duplicate_outreach.length}</h2><p class="sub">Brands touched by both warm and cold channels. Bet 4 aims for zero.</p>
      <div class="list scroll">${o.duplicate_outreach.map((d) => `<div class="it"><div class="grow"><b>${esc(d.brand_name)}</b><div class="muted" style="font-size:12px">first touch: ${d.first_group}</div></div></div>`).join("") || '<div class="empty">None</div>'}</div></div>
  </div>`;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-quicktask]"); if (!b) return;
  try { await api("/api/tasks", { method: "POST", body: JSON.parse(b.dataset.quicktask) }); toast("Task added to the board"); b.disabled = true; b.textContent = "Added"; }
  catch (err) { toast(err.message, true); }
});

function tvCard(r) {
  const f = (x) => x == null ? "—" : r.format === "inr" ? inr(x) : (Math.round(x * 10) / 10);
  const a = r.actual, t = r.target, pj = r.projected;
  const pa = t && a != null ? Math.min(100, a / t * 100) : 0, pp = t && pj != null ? Math.min(100, pj / t * 100) : 0;
  return `<div class="card" data-tip="${esc(r.note)}"><div class="kpi"><div class="l">${esc(r.metric)} ${chip(r.status)}</div></div>
    <div class="v">${a == null ? "Unknown" : f(a)} <span class="t">/ ${f(t)} target</span></div>
    <div class="bar" style="position:relative"><i class="proj" style="width:${pp}%;position:absolute"></i><i style="width:${pa}%;position:relative"></i></div>
    <div class="t" style="margin-top:6px">${pj != null ? `Projected by festival: <b>${f(pj)}</b>` : "No projection"} · ${esc(r.source)}</div></div>`;
}
const EVL = { dataset: "Dataset", external: "External", assumption: "Assumption", "dataset+assumption": "Dataset + judgement", plan: "Plan target" };
const evBadge = (e) => `<span class="ev ${e.replace("+", "-")}">${EVL[e] || e}</span>`;
const unitFmt = (u, x) => x == null ? "—" : u === "pct" ? pct(x) : u === "inr" ? inr(x) : u === "days" ? `${x} d` : String(Math.round(x * 100) / 100);

/* ---------------- plan & projection ---------------- */
async function renderPlan(v) {
  const [p, pj] = await Promise.all([api("/api/plan"), api("/api/projection")]);
  const B = p.base, St = p.stretch;
  const row = (label, f) => `<tr><td>${label}</td><td class="num"><b>${f(B)}</b></td><td class="num"><b>${f(St)}</b></td></tr>`;
  const maxS = Math.max(1, ...p.sensitivity.map((x) => Math.abs(x.cash_change_inr)));
  const groups = [...new Set(p.inputs.map((i) => i.group))];
  v.innerHTML = `<h2>Plan model and projection</h2><p class="sub">Same logic as the strategy workbook. Every input is labelled: ${Object.keys(EVL).map(evBadge).join(" ")}. Edit any base or stretch value and every output, the projection, the Overview and the AI analyst update.</p>
  <div class="grid two">
    <div class="card"><h2>Plan outputs</h2><p class="sub">Funnel → signed value → expected cash collected by the cutoff.</p>
      <table><thead><tr><th>Line</th><th class="num">Base</th><th class="num">Stretch</th></tr></thead><tbody>
      ${row("Prospects (brands approached)", (m) => m.funnel.total.brands.toFixed(1))}
      ${row("Conversations", (m) => m.funnel.total.conversations.toFixed(1))}
      ${row("Proposals", (m) => m.funnel.total.proposals.toFixed(1))}
      ${row("Signed deals", (m) => m.funnel.total.signed.toFixed(1))}
      ${row("  of which warm / referral / cold", (m) => `${m.funnel.warm.signed.toFixed(1)} / ${m.funnel.referral.signed.toFixed(1)} / ${m.funnel.cold.signed.toFixed(2)}`)}
      ${row("Average deal (tier mix)", (m) => inr(m.avg_deal_inr))}
      ${row("Signed value (not cash)", (m) => inr(m.signed_value_inr))}
      ${row("Deposit / signing cash", (m) => inr(m.deposit_cash_inr))}
      ${row("Balance cash", (m) => inr(m.balance_cash_inr))}
      ${row("<b>Expected cash by cutoff</b>", (m) => inr(m.expected_cash_inr))}
      ${row("Collection fraction", (m) => pct(m.collection_fraction))}
      ${row("Cash target", (m) => inr(m.cash_target_inr))}
      ${row("Gap to target", (m) => `<span class="delta ${m.gap_to_target_inr >= 0 ? "up" : "down"}">${m.gap_to_target_inr >= 0 ? "+" : ""}${inr(Math.abs(m.gap_to_target_inr)).replace("₹", m.gap_to_target_inr < 0 ? "−₹" : "₹")}</span>`)}
      </tbody></table>
      ${[B, St].some((m) => !m.checks.mix_sums_to_100) ? '<div class="banner sim" style="margin-top:8px">Tier mix does not sum to 100%: fix the mix inputs.</div>' : ""}
      ${[B, St].some((m) => !m.checks.balance_due_not_after_cutoff) ? '<div class="banner sim" style="margin-top:8px">Balance is due after the cash cutoff: no balance can count.</div>' : ""}
    </div>
    <div class="card"><h2>Projection from the live pipeline</h2><p class="sub">${esc(pj.method)}</p>
      <table><thead><tr><th></th><th class="num">Base</th><th class="num">Stretch</th></tr></thead><tbody>
      <tr><td>Signed deals now</td><td class="num">${pj.base.signed_deals_now}</td><td class="num">${pj.stretch.signed_deals_now}</td></tr>
      <tr><td>Expected additional deals</td><td class="num">${pj.base.expected_additional_deals}</td><td class="num">${pj.stretch.expected_additional_deals}</td></tr>
      <tr><td>Projected signed value</td><td class="num">${inr(pj.base.projected_signed_value_inr)}</td><td class="num">${inr(pj.stretch.projected_signed_value_inr)}</td></tr>
      <tr><td><b>Projected cash by festival</b></td><td class="num"><b>${inr(pj.base.projected_cash_inr)}</b></td><td class="num"><b>${inr(pj.stretch.projected_cash_inr)}</b></td></tr>
      <tr><td>vs cash target</td><td class="num">${inr(pj.base.cash_target_inr)}</td><td class="num">${inr(pj.stretch.cash_target_inr)}</td></tr>
      </tbody></table>
      <p class="sub" style="margin-top:6px">Basis: ${esc(pj.base.basis)}. ${pj.days_to_festival} days to the festival.</p>
      <h2 style="margin-top:10px">Open deals with most expected value</h2>
      <div class="list scroll" style="max-height:190px">${pj.base.top_open_deals.map((d) => `<div class="it"><div class="grow"><b>${esc(d.brand_name)}</b> <span class="tag ${d.channel_group}">${d.channel_group}</span>
        <div class="muted" style="font-size:12px">${stageLabel(d.stage)} · ${d.days_in_stage} days · P(win) ${pct(d.p_win)}</div></div><b>${inr(d.expected_value_inr)}</b></div>`).join("") || '<div class="empty">No open cash deals</div>'}</div>
    </div>
  </div>
  <div class="grid two">
    <div class="card"><div style="display:flex;justify-content:space-between;align-items:center"><h2>Inputs</h2><button class="ghost small" id="planReset">Reset to defaults</button></div>
      <p class="sub">Observed = the live dataset value where one exists. Probabilities are entered as decimals (0.85 = 85%).</p>
      <div class="tablewrap" style="max-height:560px"><table><thead><tr><th>Input</th><th>Evidence</th><th class="num">Observed</th><th class="num">Base</th><th class="num">Stretch</th></tr></thead><tbody>
      ${groups.map((g) => `<tr><td colspan="5" style="background:var(--panel);font-weight:650;font-size:12px">${esc(g)}</td></tr>` + p.inputs.filter((i) => i.group === g).map((i) => `<tr data-in="${i.key}" data-tip="${esc(i.note)}">
        <td>${esc(i.label)}${i.edited ? ' <span class="tag">edited</span>' : ""}</td><td>${evBadge(i.evidence)}</td><td class="num">${i.observed != null ? unitFmt(i.unit, i.observed) : "—"}</td>
        <td class="num"><input class="num" data-side="base" value="${i.base}"></td><td class="num"><input class="num" data-side="stretch" value="${i.stretch}"></td></tr>`).join("")).join("")}
      </tbody></table></div></div>
    <div class="card"><h2>Which inputs move cash most</h2><p class="sub">Swing in base expected cash when one input moves down and up (±10 points for probabilities, ±20% for counts, supply and deal size), the workbook's method. Validate the top ones first.</p>
      <div class="sens">${p.sensitivity.map((x) => `<div>${esc(x.label)} ${evBadge(x.evidence)}</div>
        <div><div class="b ${x.cash_change_inr < 0 ? "neg" : ""}" style="width:${Math.abs(x.cash_change_inr) / maxS * 100}%" data-tip="${esc(x.step)}: ${inr(x.cash_low_inr)} to ${inr(x.cash_high_inr)}"></div></div>
        <div class="num" style="text-align:right">#${x.rank} · ${inr(x.swing_inr)}</div>`).join("")}</div>
      <h2 style="margin-top:16px">Dataset targets</h2><p class="sub">Editing adds a new target version effective at the current as-of moment, so earlier views keep their targets.</p>
      <form class="filters" id="tgtForm"><label class="muted">Qualified brands goal <input class="num" name="qualified_goal"></label>
        <label class="muted">Confirmed deals goal <input class="num" name="confirmed_goal"></label><button>Save targets</button></form>
    </div>
  </div>`;
  v.querySelectorAll("tr[data-in] input").forEach((inp) => inp.addEventListener("change", async (e) => {
    const key = e.target.closest("tr").dataset.in, val = Number(e.target.value);
    if (Number.isNaN(val)) return toast("Enter a number", true);
    try { await api(`/api/plan/inputs/${key}`, { method: "POST", body: { [e.target.dataset.side]: val } }); toast("Input saved; outputs updated"); renderPlan(v); }
    catch (err) { toast(err.message, true); renderPlan(v); }
  }));
  $("#planReset").addEventListener("click", async () => { if (!confirm("Reset every plan input to its default?")) return; await api("/api/plan/reset", { method: "POST" }); renderPlan(v); });
  $("#tgtForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const body = Object.fromEntries(new FormData(e.target));
    try { await api("/api/targets", { method: "POST", body }); toast("Targets saved"); renderPlan(v); } catch (err) { toast(err.message, true); }
  });
}

/* ---------------- pipeline ---------------- */
const PF = { stage: "", group: "", open: false, q: "" };
async function renderPipeline(v) {
  const [rows, camps, brands] = await Promise.all([api("/api/pipeline"), api("/api/campaigns"), S.brands.length ? S.brands : api("/api/brands")]);
  S.brands = brands;
  const campOpts = camps.map((c) => `<option value="${c.campaign_id}">${esc(c.name)} (${c.channel_group})</option>`).join("");
  const list = rows.filter((o) => (!PF.stage || o.stage === PF.stage) && (!PF.group || o.channel_group === PF.group) && (!PF.open || o.is_open)
    && (!PF.q || `${o.brand_name} ${o.name} ${o.opp_id}`.toLowerCase().includes(PF.q.toLowerCase())));
  v.innerHTML = `<h2>Opportunities</h2><p class="sub">Latest version of each opportunity as of ${esc(S.settings.as_of)}. Editing a stage or value adds a new version (the dataset history is never overwritten) and updates every chart.</p>
  <div class="filters">
    <input id="pq" placeholder="Search brand or ID" value="${esc(PF.q)}">
    <select id="ps"><option value="">All stages</option>${STAGES.map((s) => `<option ${PF.stage === s ? "selected" : ""} value="${s}">${stageLabel(s)}</option>`).join("")}</select>
    <select id="pg"><option value="">Warm and cold</option><option ${PF.group === "warm" ? "selected" : ""} value="warm">Warm</option><option ${PF.group === "cold" ? "selected" : ""} value="cold">Cold</option></select>
    <label class="muted"><input type="checkbox" id="po" ${PF.open ? "checked" : ""}> Open only</label>
    <span class="muted">${list.length} of ${rows.length}</span>
  </div>
  <div class="grid two" style="margin-bottom:6px">
    <details class="add card"><summary>+ New opportunity</summary><form class="form" id="newOpp" style="grid-template-columns:1fr 1fr">
      <input name="brand_id" list="brandList2" placeholder="Existing brand ID"><input name="new_brand_name" placeholder="…or new brand name">
      <select name="campaign_id" required><option value="">Originating campaign</option>${campOpts}</select>
      <select name="stage">${STAGES.slice(0, 5).map((s) => `<option value="${s}">${stageLabel(s)}</option>`).join("")}</select>
      <input name="proposed_value" type="number" min="0" step="5000" placeholder="Proposed value ₹">
      <select name="support_type"><option value="cash">Cash</option><option value="in_kind">In-kind</option></select>
      <input name="at" type="date" title="Date (defaults to the as-of date)"><button>Add opportunity</button></form></details>
    <details class="add card"><summary>+ Log outreach or response</summary><form class="form" id="newInt" style="grid-template-columns:1fr 1fr">
      <input name="brand_id" list="brandList2" placeholder="Existing brand ID"><input name="new_brand_name" placeholder="…or new brand name">
      <select name="campaign_id" required><option value="">Campaign</option>${campOpts}</select>
      <select name="event_type">${["outreach_sent", "replied", "meeting_booked", "meeting_held", "introduction_received", "web_inbound", "opt_out"].map((x) => `<option>${x}</option>`).join("")}</select>
      <input name="summary" placeholder="Note"><input name="at" type="date" title="Date (defaults to the as-of date)"><button>Log it</button></form></details>
  </div>
  <datalist id="brandList2">${brands.map((b) => `<option value="${b.brand_id}">${esc(b.name)}</option>`).join("")}</datalist>
  <div class="tablewrap"><table><thead><tr><th>Opportunity</th><th>Channel</th><th>Type</th><th>Stage / proposed value</th><th class="num">Days in stage</th><th class="num">Confirmed</th><th class="num">Paid</th><th></th></tr></thead><tbody>
  ${list.map((o) => `<tr data-opp="${o.opp_id}">
    <td><b>${esc(o.brand_name)}</b> <span class="muted">${o.opp_id}</span>${o.edited_in_app ? ' <span class="tag">edited</span>' : ""}<div class="muted" style="font-size:12px">${esc(o.campaign_name)} · created ${day(o.created_at)}${o.open_tasks ? ` · ${o.open_tasks} open task(s)` : ""}</div></td>
    <td><span class="tag ${o.channel_group}">${o.channel_group}</span></td><td>${o.support_type === "cash" ? "Cash" : '<span class="tag">in-kind</span>'}</td>
    <td><div class="row-edit"><select class="e-stage">${STAGES.map((s) => `<option ${o.stage === s ? "selected" : ""} value="${s}">${stageLabel(s)}</option>`).join("")}</select>
      <input class="e-val" type="number" min="0" step="5000" value="${o.proposed_value}"><button class="ghost small e-save" hidden>Save</button></div></td>
    <td class="num">${o.is_open ? `${o.days_in_stage}${o.flag ? " " + chip(o.flag) : ""}` : "—"}</td>
    <td class="num">${o.confirmed_value ? inr(o.confirmed_value) : "—"}</td>
    <td class="num">${o.paid_inr ? inr(o.paid_inr) + (o.paid_simulated ? ' <span class="tag sim">SIM</span>' : "") : "—"}</td>
    <td><button class="ghost small" data-quicktask='${esc(JSON.stringify({ title: `Follow up ${o.brand_name} (${stageLabel(o.stage)})`, opp_id: o.opp_id, brand_id: o.brand_id, priority: o.flag ? "high" : "medium" }))}'>+ Task</button></td></tr>`).join("")}
  </tbody></table></div>`;
  const submitForm = (id, path, msg) => $(id).addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = Object.fromEntries([...new FormData(e.target)].filter(([, x]) => x !== ""));
    try { await api(path, { method: "POST", body }); toast(msg); S.brands = []; renderPipeline(v); } catch (err) { toast(err.message, true); }
  });
  submitForm("#newOpp", "/api/opportunities", "Opportunity added; analytics updated");
  submitForm("#newInt", "/api/interactions", "Logged; analytics updated");
  $("#pq").addEventListener("input", (e) => { PF.q = e.target.value; clearTimeout(S.pt); S.pt = setTimeout(() => renderPipeline(v).then(() => $("#pq").focus()), 250); });
  $("#ps").addEventListener("change", (e) => { PF.stage = e.target.value; renderPipeline(v); });
  $("#pg").addEventListener("change", (e) => { PF.group = e.target.value; renderPipeline(v); });
  $("#po").addEventListener("change", (e) => { PF.open = e.target.checked; renderPipeline(v); });
  v.querySelectorAll("tr[data-opp]").forEach((tr) => {
    const save = $(".e-save", tr);
    tr.querySelectorAll(".e-stage,.e-val").forEach((el) => el.addEventListener("input", () => { save.hidden = false; }));
    save.addEventListener("click", async () => {
      try {
        await api(`/api/opportunities/${tr.dataset.opp}`, { method: "POST", body: { stage: $(".e-stage", tr).value, proposed_value: Number($(".e-val", tr).value) } });
        toast("Saved as a new version; analytics updated"); renderPipeline(v);
      } catch (err) { toast(err.message, true); }
    });
  });
}

/* ---------------- bets & budget ---------------- */
async function renderBets(v) {
  const bets = await api("/api/bets"); S.bets = bets;
  const s = S.settings;
  const totalBudget = bets.reduce((a, b) => a + b.budget_inr, 0) + s.shared_tooling_budget;
  const totalSpent = bets.reduce((a, b) => a + b.spent_inr, 0) + s.shared_tooling_spent;
  v.innerHTML = `<h2>Five ranked bets</h2><p class="sub">Status, budget and spend are editable and saved. Budget is incremental cash spend; cash at stake is each bet's share of the base-to-stretch bridge, not spend.</p>
  <div class="grid kpis" style="grid-template-columns:repeat(4,1fr)">
    <div class="card kpi"><div class="l">All-in budget</div><div class="v">${inr(totalBudget)}</div><div class="n">Bets + shared tooling</div></div>
    <div class="card kpi"><div class="l">Spent so far</div><div class="v">${inr(totalSpent)}</div><div class="bar"><i style="width:${totalBudget ? Math.min(100, totalSpent / totalBudget * 100) : 0}%"></i></div></div>
    <div class="card kpi"><div class="l">Shared tooling (hosting, domain, email)</div>
      <div class="kv" style="margin-top:6px"><label>Budget<input type="number" min="0" id="tb" value="${s.shared_tooling_budget}"></label><label>Spent<input type="number" min="0" id="ts" value="${s.shared_tooling_spent}"></label></div></div>
    <div class="card kpi"><div class="l">Active bets</div><div class="v">${bets.filter((b) => ["active", "scaled", "changed"].includes(b.status)).length} / ${bets.length}</div><div class="n">${bets.filter((b) => b.status === "stopped").length} stopped</div></div>
  </div>
  <div class="grid bets">${bets.map((b) => `<div class="card bet" data-bet="${b.bet_id}">
    <h3><span class="rank">${b.rank}</span>${esc(b.name)}</h3>
    <div class="desc">${esc(b.description)}</div>
    <div class="kv">
      <label>Status<select class="b-status">${["planned", "active", "scaled", "changed", "paused", "stopped"].map((x) => `<option ${b.status === x ? "selected" : ""}>${x}</option>`).join("")}</select></label>
      <label>Owner<input class="b-owner" value="${esc(b.owner || "")}"></label>
      <label>Budget (₹)<input class="b-budget" type="number" min="0" value="${b.budget_inr}"></label>
      <label>Spent (₹)<input class="b-spent" type="number" min="0" value="${b.spent_inr}"></label>
    </div>
    <div class="kv" style="margin-top:8px;font-size:12.5px"><div><span class="muted">Cash at stake</span><br><b>${inr(b.cash_at_stake_inr)}</b></div><div><span class="muted">Timeline</span><br><b>Weeks ${b.start_week}–${b.end_week}</b></div>
      <div><span class="muted">Test</span><br>${esc(b.test)}</div><div><span class="muted">KPI target</span><br>${esc(b.kpi)}: <b>${esc(b.kpi_target)}</b></div></div>
    <div class="livekpi">${b.live_kpi ? `${chip(b.live_kpi.status)} <b>${fmt(b.live_kpi.value, b.live_kpi.format)}</b> <span class="muted">${esc(b.live_kpi.detail)}</span>` : "No live KPI"}</div>
    <div class="bar" title="tasks done"><i style="width:${b.tasks_total ? b.tasks_done / b.tasks_total * 100 : 0}%"></i></div>
    <div class="muted" style="font-size:12px;margin-top:4px">${b.tasks_done} of ${b.tasks_total} tasks done · updated ${esc(b.updated_at)}</div>
  </div>`).join("")}</div>`;
  v.querySelectorAll("[data-bet]").forEach((card) => {
    const id = card.dataset.bet;
    const save = async (body) => { try { await api(`/api/bets/${id}`, { method: "PATCH", body }); toast("Bet saved"); renderBets(v); } catch (err) { toast(err.message, true); } };
    $(".b-status", card).addEventListener("change", (e) => save({ status: e.target.value }));
    $(".b-owner", card).addEventListener("change", (e) => save({ owner: e.target.value }));
    $(".b-budget", card).addEventListener("change", (e) => save({ budget_inr: e.target.value }));
    $(".b-spent", card).addEventListener("change", (e) => save({ spent_inr: e.target.value }));
  });
  const saveTool = async (body) => { try { await api("/api/settings", { method: "POST", body }); await loadSettings(); renderBets(v); toast("Saved"); } catch (err) { toast(err.message, true); } };
  $("#tb").addEventListener("change", (e) => saveTool({ shared_tooling_budget: e.target.value }));
  $("#ts").addEventListener("change", (e) => saveTool({ shared_tooling_spent: e.target.value }));
}

/* ---------------- tasks ---------------- */
async function renderTasks(v) {
  const [tasks, bets, brands] = await Promise.all([api("/api/tasks"), api("/api/bets"), S.brands.length ? S.brands : api("/api/brands")]);
  S.brands = brands; S.bets = bets;
  const col = (st, name) => {
    const items = tasks.filter((t) => t.status === st);
    return `<div class="col"><h3>${name}<span class="muted">${items.length}</span></h3>${items.map(taskCard).join("") || '<div class="empty">Nothing here</div>'}</div>`;
  };
  v.innerHTML = `<h2>Task board</h2><p class="sub">Tasks persist and link to bets, brands and opportunities. Tasks proposed by the AI analyst appear here only after you confirm them.</p>
  <div class="card" style="margin-bottom:12px"><form class="form" id="newTask">
    <input name="title" placeholder="New task title" required>
    <select name="bet_id"><option value="">No bet</option>${bets.map((b) => `<option value="${b.bet_id}">${b.rank}. ${esc(b.name)}</option>`).join("")}</select>
    <select name="priority"><option value="high">High</option><option value="medium" selected>Medium</option><option value="low">Low</option></select>
    <input name="due_date" type="date">
    <input name="brand_id" list="brandList" placeholder="Brand ID (optional)">
    <input name="opp_id" placeholder="Opportunity ID (optional)">
    <input name="owner" placeholder="Owner">
    <button type="submit">Add task</button>
    <textarea name="detail" rows="2" placeholder="Detail: why, and what done looks like"></textarea>
  </form><datalist id="brandList">${brands.map((b) => `<option value="${b.brand_id}">${esc(b.name)}</option>`).join("")}</datalist></div>
  <div class="grid board">${col("todo", "To do")}${col("doing", "Doing")}${col("done", "Done")}</div>`;
  $("#newTask").addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target)); if (body.bet_id) body.bet_id = Number(body.bet_id);
    try { await api("/api/tasks", { method: "POST", body }); toast("Task added"); renderTasks(v); } catch (err) { toast(err.message, true); }
  });
  v.querySelectorAll("[data-task]").forEach((el) => {
    const id = el.dataset.task;
    el.querySelectorAll("[data-move]").forEach((b) => b.addEventListener("click", async () => {
      await api(`/api/tasks/${id}`, { method: "PATCH", body: { status: b.dataset.move } }); renderTasks(v);
    }));
    $("[data-del]", el).addEventListener("click", async () => {
      if (!confirm("Delete this task?")) return; await api(`/api/tasks/${id}`, { method: "DELETE" }); toast("Task deleted"); renderTasks(v);
    });
    $("[data-edit]", el).addEventListener("click", async () => {
      const title = prompt("Task title", $(".t", el).textContent); if (title == null || !title.trim()) return;
      await api(`/api/tasks/${id}`, { method: "PATCH", body: { title } }); renderTasks(v);
    });
  });
}
function taskCard(t) {
  const moves = { todo: [["doing", "Start"], ["done", "Done"]], doing: [["todo", "Back"], ["done", "Done"]], done: [["todo", "Reopen"]] }[t.status];
  return `<div class="task prio-${t.priority}" data-task="${t.task_id}">
    <div class="t">${esc(t.title)}</div>${t.detail ? `<div class="d">${esc(t.detail)}</div>` : ""}
    <div class="meta">${t.created_by !== "user" ? '<span class="tag ai">AI · confirmed</span>' : ""}${t.bet_name ? `<span class="tag">Bet: ${esc(t.bet_name)}</span>` : ""}
      ${t.brand_name ? `<span class="tag">${esc(t.brand_name)}</span>` : ""}${t.opp_id ? `<span class="tag">${esc(t.opp_id)}</span>` : ""}
      ${t.due_date ? `<span>due ${esc(t.due_date)}</span>` : ""}${t.owner ? `<span>· ${esc(t.owner)}</span>` : ""}<span>· ${t.priority}</span></div>
    <div class="acts">${moves.map(([s, l]) => `<button class="ghost small" data-move="${s}">${l}</button>`).join("")}
      <button class="ghost small" data-edit>Rename</button><button class="danger small" data-del>Delete</button></div></div>`;
}

/* ---------------- campaigns ---------------- */
async function renderCampaigns(v) {
  const [rows, bets] = await Promise.all([api("/api/campaigns"), api("/api/bets")]);
  const sumB = rows.reduce((a, c) => a + c.budget_inr, 0), sumS = rows.reduce((a, c) => a + c.spent_inr, 0);
  v.innerHTML = `<h2>Acquisition campaigns</h2><p class="sub">Brands count once, by first-touch campaign; opportunities by originating campaign. Health is judged on outcomes once there is enough volume. Status, owner, budget, spend and signed-deal target are editable. Campaign association is observational.</p>
  <div class="grid kpis" style="grid-template-columns:repeat(4,1fr)">
    <div class="card kpi"><div class="l">Campaigns</div><div class="v">${rows.length}</div><div class="n">${rows.filter((c) => c.source === "app").length} created in this app</div></div>
    <div class="card kpi"><div class="l">Healthy / to change / to stop</div><div class="v">${rows.filter((c) => c.health === "scale").length} / ${rows.filter((c) => c.health === "change").length} / ${rows.filter((c) => c.health === "stop").length}</div></div>
    <div class="card kpi"><div class="l">Campaign budget</div><div class="v">${inr(sumB)}</div><div class="n">Spent ${inr(sumS)}</div></div>
    <div class="card kpi"><div class="l">Signed value by campaign</div><div class="v">${inr(rows.reduce((a, c) => a + c.signed_value_inr, 0))}</div><div class="n">Open ${inr(rows.reduce((a, c) => a + c.open_value_inr, 0))}</div></div>
  </div>
  <details class="add card"><summary>+ New campaign</summary><form class="form" id="newCamp">
    <input name="name" placeholder="Campaign name" required><select name="channel_group"><option value="warm">Warm</option><option value="cold">Cold</option></select>
    <input name="channel" placeholder="Channel (e.g. introduction)"><input name="owner" placeholder="Owner">
    <input name="budget_inr" type="number" min="0" placeholder="Budget ₹"><input name="target_signed" type="number" min="0" placeholder="Target signed deals">
    <select name="bet_id"><option value="">Linked bet</option>${bets.map((b) => `<option value="${b.bet_id}">${b.rank}. ${esc(b.name)}</option>`).join("")}</select>
    <input name="planned_end" type="date" title="Planned end"><textarea name="objective" rows="1" placeholder="Objective"></textarea><button>Create campaign</button></form></details>
  <div class="tablewrap"><table><thead><tr><th>Campaign</th><th>Health</th><th>Status / owner</th><th class="num">Budget / spent ₹</th><th class="num">Brands</th><th class="num">Meet</th><th class="num">Opps</th><th class="num">Prop.</th><th class="num">Signed</th><th class="num">Target</th><th class="num">Opp → signed</th><th class="num">Cost / signed</th><th>Biggest drop-off</th></tr></thead><tbody>
  ${rows.map((c) => `<tr data-camp="${c.campaign_id}"><td><b>${esc(c.name)}</b> <span class="tag ${c.channel_group}">${c.channel_group}</span>${c.source === "app" ? ' <span class="tag">new</span>' : ""}<div class="muted" style="font-size:12px">${esc(c.channel)} · ${c.outreach_sent} outreach sent${c.stale_open ? ` · ${c.stale_open} stale` : ""}</div></td>
    <td data-tip="${esc(c.health_reason)}">${chip(c.health)}</td>
    <td><div class="row-edit" style="flex-direction:column;align-items:stretch"><select class="c-status">${["planned", "active", "scaled", "changed", "paused", "stopped", "completed"].map((x) => `<option ${c.status === x ? "selected" : ""}>${x}</option>`).join("")}</select>
      <input class="c-owner" value="${esc(c.owner || "")}" placeholder="owner" style="width:110px"></div></td>
    <td class="num"><input class="num c-budget" value="${c.budget_inr}"><br><input class="num c-spent" value="${c.spent_inr}" style="margin-top:3px"></td>
    <td class="num">${c.first_touch_brands}</td><td class="num">${c.brands_with_meeting}</td><td class="num">${c.opportunities}</td><td class="num">${c.proposals}</td><td class="num"><b>${c.signed}</b></td>
    <td class="num"><input class="num c-target" value="${c.target_signed ?? ""}" style="width:54px"></td>
    <td class="num">${c.opp_to_signed == null ? "—" : pct(c.opp_to_signed)}</td><td class="num">${c.cost_per_signed_inr ? inr(c.cost_per_signed_inr) : "—"}</td>
    <td class="muted" style="font-size:12px">${c.biggest_dropoff ? `${esc(c.biggest_dropoff.step)} (${pct(c.biggest_dropoff.lost_share)} lost)` : "—"}</td></tr>`).join("")}
  </tbody></table></div>`;
  $("#newCamp").addEventListener("submit", async (e) => {
    e.preventDefault(); const body = Object.fromEntries([...new FormData(e.target)].filter(([, x]) => x !== ""));
    try { await api("/api/campaigns", { method: "POST", body }); toast("Campaign created"); renderCampaigns(v); } catch (err) { toast(err.message, true); }
  });
  v.querySelectorAll("tr[data-camp]").forEach((tr) => {
    const save = async (body) => { try { await api(`/api/campaigns/${tr.dataset.camp}`, { method: "PATCH", body }); toast("Campaign saved"); renderCampaigns(v); } catch (err) { toast(err.message, true); } };
    $(".c-status", tr).addEventListener("change", (e) => save({ status: e.target.value }));
    $(".c-owner", tr).addEventListener("change", (e) => save({ owner: e.target.value }));
    $(".c-budget", tr).addEventListener("change", (e) => save({ budget_inr: e.target.value }));
    $(".c-spent", tr).addEventListener("change", (e) => save({ spent_inr: e.target.value }));
    $(".c-target", tr).addEventListener("change", (e) => save({ target_signed: e.target.value }));
  });
}

/* ---------------- data & payments ---------------- */
async function renderData(v) {
  await loadSettings();
  const [rep, pays, act] = await Promise.all([api("/api/dataset/report"), api("/api/payments"), api("/api/activity")]);
  const tables = rep.last_import ? rep.last_import.report.tables : {};
  v.innerHTML = `<div class="grid two">
    <div class="card"><h2>Dataset</h2>
      <p class="sub">Saved copy: ${S.settings.storage.configured ? (S.settings.storage.last_error ? `<span class="chip stop">Problem</span> ${esc(S.settings.storage.last_error)}` : `<span class="chip scale">On</span> last saved ${esc(S.settings.storage.last_backup || "not yet")}${S.settings.storage.last_restore ? `, restored ${esc(S.settings.storage.last_restore)}` : ""}`) : "Off (local only). Changes are kept in this computer's database."}</p><p class="sub">Last import: <b>${esc(rep.last_import?.file)}</b> at ${esc(rep.last_import?.at)}. Duplicate rows (same stable ID) are removed on import. ${rep.app_edits} opportunity edit(s) made in the app are kept on top of the data.</p>
      <table><thead><tr><th>Table</th><th class="num">Rows in file</th><th class="num">Kept</th><th class="num">Duplicates removed</th></tr></thead><tbody>
      ${Object.entries(tables).map(([t, r]) => `<tr><td>${t}</td><td class="num">${r.raw_rows}</td><td class="num">${r.kept}</td><td class="num">${r.duplicate_ids_removed || ""}</td></tr>`).join("")}</tbody></table>
      <div class="filters" style="margin-top:12px">
        <input type="file" id="xlsx" accept=".xlsx"><button id="upload">Upload changed dataset</button>
        <button class="ghost" id="reset">Reset to original data</button>
        <button class="danger" id="fullReset" title="Back to how a first-time visitor should see the app">Full reset (clean slate)</button></div>
      <p class="sub">An upload must keep the same sheet and column names. Analytics and the AI analyst read the new data immediately.</p></div>
    <div class="card"><h2>Payments</h2><p class="sub">The source dataset has <b>no payment records</b>, so real cash collected is unknown until payments are recorded here. Simulated rows exist only for demonstration and are always labelled.</p>
      <form class="form" id="payForm" style="grid-template-columns:1fr 1fr 1fr 1fr">
        <input name="opp_id" placeholder="Opportunity ID" required><select name="kind"><option>deposit</option><option>balance</option></select>
        <input name="amount_inr" type="number" min="1" placeholder="Amount ₹" required><input name="paid_at" type="date" title="Paid on">
        <input name="due_at" type="date" title="Due on" class="wide"><button type="submit">Record real payment</button></form>
      <div class="filters" style="margin-top:10px"><button class="ghost" id="simGen">Generate simulated payments</button><button class="ghost" id="simClear">Clear simulated</button></div>
      <div class="tablewrap" style="max-height:260px"><table><thead><tr><th>Opp</th><th>Kind</th><th class="num">Amount</th><th>Due</th><th>Paid</th><th></th></tr></thead><tbody>
      ${pays.map((p) => `<tr><td>${esc(p.opp_id)} ${p.simulated ? '<span class="tag sim">SIMULATED</span>' : '<span class="tag">real</span>'}</td><td>${p.kind}</td><td class="num">${inr(p.amount_inr)}</td><td>${day(p.due_at)}</td><td>${day(p.paid_at) || "unpaid"}</td>
        <td>${p.simulated ? "" : `<button class="danger small" data-delpay="${p.payment_id}">Delete</button>`}</td></tr>`).join("") || '<tr><td colspan="6" class="empty">No payment records</td></tr>'}</tbody></table></div></div>
  </div>
  <div class="card" style="margin-top:12px"><h2>Activity log</h2><p class="sub">Every change made in the app, newest first.</p>
    <div class="tablewrap" style="max-height:300px"><table><tbody>${act.map((a) => `<tr><td class="muted" style="white-space:nowrap">${esc(a.at)}</td><td>${esc(a.actor)}</td><td>${esc(a.action)}</td><td>${esc(a.detail)}</td></tr>`).join("")}</tbody></table></div></div>`;
  $("#upload").addEventListener("click", async () => {
    const f = $("#xlsx").files[0]; if (!f) return toast("Choose an .xlsx file first", true);
    const fd = new FormData(); fd.append("file", f);
    try { const r = await api("/api/dataset/upload", { method: "POST", body: fd }); toast(`Imported ${r.file}`); renderData(v); } catch (err) { toast(err.message, true); }
  });
  $("#reset").addEventListener("click", async () => {
    if (!confirm("Re-import the original sponsor dataset? Tasks, bets and payments are kept.")) return;
    const clear = confirm("Also remove the opportunity edits made in this app? (OK = remove them, Cancel = keep them)");
    await api("/api/dataset/reset", { method: "POST", body: { clear_app_edits: clear } }); toast("Original data restored"); renderData(v);
  });
  $("#fullReset").addEventListener("click", async () => {
    if (!confirm("Full reset: restore the original dataset and remove EVERYTHING added in the app (tasks, new campaigns, deals, outreach, payments, edited targets and plan inputs, settings, chats and the activity log). This cannot be undone. Continue?")) return;
    try {
      await api("/api/dataset/reset", { method: "POST", body: { full: true } });
      S.session = null; localStorage.removeItem("risa_session");
      await loadSettings(); banner(); await loadChat(); toast("Clean slate restored"); renderData(v);
    } catch (err) { toast(err.message, true); }
  });
  $("#simGen").addEventListener("click", async () => { const r = await api("/api/payments/simulate", { method: "POST", body: {} }); await loadSettings(); banner(); toast(`Generated simulated payments for ${r.generated} deals`); renderData(v); });
  $("#simClear").addEventListener("click", async () => { await api("/api/payments/simulate", { method: "POST", body: { clear: true } }); await loadSettings(); banner(); toast("Simulated payments cleared"); renderData(v); });
  $("#payForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const body = Object.fromEntries(new FormData(e.target));
    try { await api("/api/payments", { method: "POST", body }); toast("Payment recorded"); renderData(v); } catch (err) { toast(err.message, true); }
  });
  v.querySelectorAll("[data-delpay]").forEach((b) => b.addEventListener("click", async () => { if (!confirm("Delete this payment record?")) return; await api(`/api/payments/${b.dataset.delpay}`, { method: "DELETE" }); renderData(v); }));
}

/* ---------------- assistant ---------------- */
function md(text) {
  let h = esc(text);
  h = h.replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
  h = h.replace(/^#{1,4} (.*)$/gm, "<b>$1</b>").replace(/^\s*[-*] /gm, "• ");
  return h;
}
function proposalCard(p) {
  const done = p.status && p.status !== "pending";
  return `<div class="proposal ${done ? "done" : ""}" data-prop="${p.proposal_id}"><div class="muted" style="font-size:11.5px">PROPOSED TASK · ${esc(p.priority || "")}${p.bet_id ? ` · bet ${p.bet_id}` : ""}${p.due_date ? ` · due ${esc(p.due_date)}` : ""}</div>
    <div class="t">${esc(p.title)}</div><div class="d">${esc(p.detail || "")}</div>
    <div class="acts">${done ? `<span class="muted">${p.status === "confirmed" ? "Added to the task board" : "Dismissed"}</span>` :
      `<button class="blue small" data-confirm>Add to tasks</button><button class="ghost small" data-dismiss>Dismiss</button>`}</div></div>`;
}
function addMsg(m) {
  const el = document.createElement("div");
  el.className = `msg ${m.role}`;
  if (m.role === "assistant") {
    el.innerHTML = md(m.text || "") + (m.proposals || []).map(proposalCard).join("") +
      (m.tools && m.tools.length ? `<details class="tools"><summary>Checked ${m.tools.length} data source${m.tools.length > 1 ? "s" : ""}</summary>${m.tools.map((t) => `<div>• ${esc(t.tool)}${t.tool === "run_sql" ? `: <code>${esc(t.input.sql)}</code>` : ""}${t.ok ? "" : " (error)"}</div>`).join("")}</details>` : "");
  } else el.textContent = m.text;
  $("#msgs").appendChild(el); $("#msgs").scrollTop = 1e9;
}
async function loadChat() {
  $("#msgs").innerHTML = "";
  if (!S.session) {
    addMsg({ role: "assistant", text: "Ask me anything about the sponsor pipeline. I answer from the live data (as of the date above), say when the data cannot answer, and can propose tasks for you to confirm." });
    return;
  }
  const h = await api(`/api/chat/${S.session}`).catch(() => ({ messages: [] }));
  if (!h.messages.length) { S.session = null; return loadChat(); }
  h.messages.forEach(addMsg);
}
$("#msgs").addEventListener("click", async (e) => {
  const card = e.target.closest("[data-prop]"); if (!card) return;
  const action = e.target.closest("[data-confirm]") ? "confirm" : e.target.closest("[data-dismiss]") ? "dismiss" : null; if (!action) return;
  try {
    const r = await api(`/api/proposals/${card.dataset.prop}`, { method: "POST", body: { action } });
    card.classList.add("done"); $(".acts", card).innerHTML = `<span class="muted">${action === "confirm" ? `Added to the task board (#${r.task_id})` : "Dismissed"}</span>`;
    toast(action === "confirm" ? "Task created" : "Proposal dismissed");
    if (S.tab === "tasks" || S.tab === "bets") render();
  } catch (err) { toast(err.message, true); }
});
async function send(text) {
  if (!text.trim()) return;
  addMsg({ role: "user", text });
  const th = document.createElement("div"); th.className = "thinking"; th.textContent = "Checking the data"; $("#msgs").appendChild(th); $("#msgs").scrollTop = 1e9;
  $("#askBtn").disabled = true;
  try {
    const r = await api("/api/chat", { method: "POST", body: { message: text, session_id: S.session } });
    S.session = r.session_id; localStorage.setItem("risa_session", r.session_id);
    th.remove(); addMsg({ role: "assistant", ...r });
  } catch (err) { th.remove(); addMsg({ role: "assistant", text: err.message }); }
  $("#askBtn").disabled = false;
}
$("#askForm").addEventListener("submit", (e) => { e.preventDefault(); const t = $("#askInput").value; $("#askInput").value = ""; send(t); });
$("#askInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#askForm").requestSubmit(); } });
$("#suggest").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) send(b.textContent); });
$("#aiFab").addEventListener("click", () => {
  $("#assistant").scrollIntoView({ behavior: "smooth", block: "start" });
  setTimeout(() => $("#askInput").focus({ preventScroll: true }), 450);
});
// on phones, hide the floating button while the assistant panel itself is on screen
if ("IntersectionObserver" in window) {
  new IntersectionObserver(([e]) => { $("#aiFab").style.visibility = e.isIntersecting ? "hidden" : "visible"; }, { threshold: 0.25 })
    .observe($("#assistant"));
}
$("#newChat").addEventListener("click", () => { S.session = null; localStorage.removeItem("risa_session"); loadChat(); });

(async function boot() {
  await loadSettings(); await render(); await loadChat();
  // links ending in #chat (for example from the GitHub README) open straight on the AI analyst
  if (location.hash === "#chat") {
    $("#assistant").scrollIntoView({ block: "start" });
    $("#askInput").focus({ preventScroll: true });
  }
})();
