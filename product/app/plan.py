"""Plan model and projections.

1. Plan model (pre-season): the same funnel and milestone-cash logic as RISA_Sponsorship_Model_v3.xlsx.
   Every input carries an evidence label (dataset / external / assumption) and, where the dataset
   can show it, the live observed value. Inputs are editable; outputs recompute instantly.
2. In-season projection: where the current pipeline (as of the as-of moment) is heading by the
   festival, using observed win rates by channel and stage plus the plan's collection assumptions.
3. Sensitivity: which inputs move expected cash the most (+10 points on probabilities, +10% on
   counts and money), so the team knows where effort and validation pay off.
"""
import datetime as dt
import json

from . import db, metrics

# key: (label, unit, base, stretch, evidence, group, note)
DEFAULT_INPUTS = {
    "supply_factor": ("Warm supply transferability factor", "x", 0.90, 1.00, "assumption", "Warm funnel",
                      "Share of the dataset's warm network we can reach for our festival."),
    "w_b2c": ("Warm: brand to conversation", "pct", 0.80, 0.82, "dataset+assumption", "Warm funnel", "Observed rate shaved for a small sample."),
    "w_c2p": ("Warm: conversation to proposal", "pct", 0.65, 0.75, "dataset+assumption", "Warm funnel",
              "Stretch converts more of the warm brands that met but got no opportunity."),
    "w_p2s": ("Warm: proposal to signed", "pct", 0.88, 0.90, "dataset+assumption", "Warm funnel", "Observed 24 of 25 is a tiny sample; haircut."),
    "asks": ("Introductions asked per signed sponsor", "num", 1.5, 2.0, "assumption", "Referral wave", "Our plan: ask every signed sponsor."),
    "intro_success": ("Share of asks that produce an introduction", "pct", 0.30, 0.40, "external", "Referral wave",
                      "External B2B referral guidance (30-50%); not campus-specific, unverified."),
    "second_degree": ("Second-degree factor on brand to conversation", "x", 0.70, 0.80, "assumption", "Referral wave",
                      "Introduced brands are one step further from the relationship."),
    "cold_brands": ("Cold test: brands approached", "num", 40, 40, "assumption", "Cold test", "Deliberately capped."),
    "c_b2c": ("Cold: brand to conversation", "pct", 0.15, 0.18, "dataset+assumption", "Cold test", "Observed rate for cold-first-touch brands."),
    "c_c2p": ("Cold: conversation to proposal", "x", 1.0, 1.0, "dataset+assumption", "Cold test", "Observed above 1 opportunity per conversation; held at 1."),
    "c_p2s": ("Cold: proposal to signed", "pct", 0.03, 0.06, "dataset+assumption", "Cold test",
              "Observed 0 of 33; (0+1)/(33+2) is about 2.9%. Strongly uncertain."),
    "price_entry": ("Entry package price", "inr", 50000, 50000, "assumption", "Deal size", "Near the low end of observed signed deals."),
    "price_core": ("Core package price", "inr", 90000, 90000, "assumption", "Deal size", "Near the observed median signed deal."),
    "price_premium": ("Premium package price", "inr", 140000, 140000, "assumption", "Deal size", "Near observed warm deals at 1.25L and above."),
    "mix_entry": ("Mix: entry", "pct", 0.35, 0.25, "assumption", "Deal size", "Mix must sum to 100%."),
    "mix_core": ("Mix: core", "pct", 0.50, 0.50, "assumption", "Deal size", ""),
    "mix_premium": ("Mix: premium", "pct", 0.15, 0.25, "assumption", "Deal size", ""),
    "deposit_share": ("Deposit share of fee", "pct", 0.50, 0.50, "assumption", "Payment terms", "A term we set."),
    "p_deposit": ("P(deposit paid by its due date)", "pct", 0.85, 0.92, "assumption", "Payment behaviour", "No payment data in the dataset."),
    "p_accept": ("P(sponsor accepts a balance due before the cutoff)", "pct", 0.60, 0.75, "assumption", "Payment behaviour",
                 "Some brands prefer paying after a post-event report."),
    "p_balance": ("P(balance paid on time, given deposit paid)", "pct", 0.85, 0.90, "assumption", "Payment behaviour", "No payment data in the dataset."),
    "p_late": ("P(very-late signer pays the full fee at signing)", "pct", 0.50, 0.60, "assumption", "Payment behaviour", "No payment data in the dataset."),
    "cutoff_days": ("Cash cutoff: days before festival start", "days", 0, 0, "assumption", "Payment terms", "0 = cash must arrive by festival start."),
    "deposit_days": ("Deposit due: days after signing", "days", 7, 7, "assumption", "Payment terms", "A term we set."),
    "balance_days": ("Balance due: days before festival start", "days", 14, 14, "assumption", "Payment terms", "A term we set."),
    "referral_delay": ("Referral wave signs this many days later", "days", 14, 14, "assumption", "Referral wave",
                       "Referred brands are reached after first-wave sponsors sign."),
    "cash_target_base": ("Cash target: base", "inr", 1130000, 1130000, "plan", "Targets", "Plan target from the deck."),
    "cash_target_stretch": ("Cash target: stretch", "inr", 2380000, 2380000, "plan", "Targets", "Plan target from the deck."),
}
PROB_KEYS = [k for k, v in DEFAULT_INPUTS.items() if v[1] == "pct"]


def init_tables(con):
    con.execute("CREATE TABLE IF NOT EXISTS plan_inputs (key TEXT PRIMARY KEY, base REAL, stretch REAL, updated_at TEXT)")


def get_inputs():
    con = db.connect()
    try:
        init_tables(con)
        saved = {r["key"]: dict(r) for r in con.execute("SELECT * FROM plan_inputs")}
    finally:
        con.close()
    out = {}
    for k, (label, unit, b, s, ev, group, note) in DEFAULT_INPUTS.items():
        row = saved.get(k)
        out[k] = {"key": k, "label": label, "unit": unit, "group": group, "evidence": ev, "note": note,
                  "base": row["base"] if row else b, "stretch": row["stretch"] if row else s,
                  "default_base": b, "default_stretch": s, "edited": bool(row)}
    return out


def set_input(key, base=None, stretch=None):
    if key not in DEFAULT_INPUTS:
        raise ValueError(f"unknown input {key}")
    cur = get_inputs()[key]
    vals = {"base": cur["base"] if base is None else float(base), "stretch": cur["stretch"] if stretch is None else float(stretch)}
    unit = DEFAULT_INPUTS[key][1]
    for side, v in vals.items():
        if v < 0:
            raise ValueError(f"{key} {side} cannot be negative")
        if unit == "pct" and v > 1:
            raise ValueError(f"{key} {side} is a probability: use a value between 0 and 1")
    with db.tx() as con:
        init_tables(con)
        con.execute("INSERT INTO plan_inputs (key, base, stretch, updated_at) VALUES (?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
                    "base=excluded.base, stretch=excluded.stretch, updated_at=excluded.updated_at",
                    (key, vals["base"], vals["stretch"], db.now_str()))
        db.log(con, "user", "plan_input", f"{key}: base {vals['base']}, stretch {vals['stretch']}")


def reset_inputs():
    with db.tx() as con:
        init_tables(con)
        con.execute("DELETE FROM plan_inputs")
        db.log(con, "user", "plan_input", "Reset all plan inputs to defaults")


# --------------------------------------------------------------------------- evidence from the dataset
def evidence(as_of=None):
    """Live observations used by the plan (warm supply, observed rates, signing-time distribution)."""
    as_of = metrics.norm_as_of(as_of)
    con = db.connect()
    try:
        ev = dict(con.execute("SELECT * FROM event").fetchone())
        opps = metrics.opp_state(con, as_of)
        touch = metrics.brand_touch(con, as_of)
    finally:
        con.close()
    out = {"as_of": as_of, "event_start": ev["starts_at"]}
    for g in ("warm", "cold"):
        brands = [t for t in touch.values() if t["first_group"] == g]
        go = [o for o in opps if o["channel_group"] == g]
        meet = sum(t["meeting"] for t in brands)
        signed = sum(o["stage"] == "partner_confirmed" for o in go)
        out[g] = {"brands": len(brands), "meetings": meet, "opportunities": len(go), "signed": signed,
                  "b2c": meet / len(brands) if brands else None, "c2p": len(go) / meet if meet else None,
                  "p2s": signed / len(go) if go else None}
    signed = [o for o in opps if o["stage"] == "partner_confirmed" and o["confirmed_at"]]
    start = metrics.parse(ev["starts_at"])
    out["signing_days_before_event"] = sorted(round((start - metrics.parse(o["confirmed_at"])).total_seconds() / 86400, 3) for o in signed)
    vals = [o["confirmed_value"] for o in signed if o["support_type"] == "cash"]
    out["mean_signed_cash_deal"] = sum(vals) / len(vals) if vals else None
    return out


def _buckets(days, full_threshold, deposit_threshold):
    n = len(days)
    if not n:
        return 0.0, 0.0, 1.0
    full = sum(d >= full_threshold for d in days)
    dep = sum(d >= deposit_threshold for d in days)
    return full / n, (dep - full) / n, 1 - dep / n


# --------------------------------------------------------------------------- the plan model
def run_model(inp, ev, side):
    v = {k: inp[k][side] if isinstance(inp[k], dict) else inp[k] for k in inp}
    days = ev["signing_days_before_event"]
    full_t = v["deposit_days"] + max(v["balance_days"], v["cutoff_days"])
    dep_t = v["deposit_days"] + v["cutoff_days"]
    b1 = _buckets(days, full_t, dep_t)
    b2 = _buckets(days, full_t + v["referral_delay"], dep_t + v["referral_delay"])

    w = {"brands": ev["warm"]["brands"] * v["supply_factor"]}
    w["conversations"] = w["brands"] * v["w_b2c"]
    w["proposals"] = w["conversations"] * v["w_c2p"]
    w["signed"] = w["proposals"] * v["w_p2s"]
    r = {"brands": w["signed"] * v["asks"] * v["intro_success"]}
    r["conversations"] = r["brands"] * v["w_b2c"] * v["second_degree"]
    r["proposals"] = r["conversations"] * v["w_c2p"]
    r["signed"] = r["proposals"] * v["w_p2s"]
    c = {"brands": v["cold_brands"]}
    c["conversations"] = c["brands"] * v["c_b2c"]
    c["proposals"] = c["conversations"] * v["c_c2p"]
    c["signed"] = c["proposals"] * v["c_p2s"]
    tot = {k: w[k] + r[k] + c[k] for k in w}

    mix = v["mix_entry"] + v["mix_core"] + v["mix_premium"]
    avg_deal = v["price_entry"] * v["mix_entry"] + v["price_core"] * v["mix_core"] + v["price_premium"] * v["mix_premium"]
    sv1 = (w["signed"] + c["signed"]) * avg_deal
    sv2 = r["signed"] * avg_deal

    d, pd, pa, pb, pl = v["deposit_share"], v["p_deposit"], v["p_accept"], v["p_balance"], v["p_late"]
    g = lambda s1, s2, s3: s1 * (d * pd + (1 - d) * pd * pa * pb) + s2 * pd * (d + (1 - d) * pa) + s3 * pl
    g1, g2 = g(*b1), g(*b2)
    cash = sv1 * g1 + sv2 * g2
    deposit_cash = (sv1 * (b1[0] + b1[1]) + sv2 * (b2[0] + b2[1])) * pd * d + (sv1 * b1[2] + sv2 * b2[2]) * pl
    target = v["cash_target_base"] if side == "base" else v["cash_target_stretch"]
    return {
        "funnel": {"warm": w, "referral": r, "cold": c, "total": tot},
        "avg_deal_inr": avg_deal, "mix_sum": mix,
        "signed_value_inr": sv1 + sv2, "expected_cash_inr": cash, "deposit_cash_inr": deposit_cash,
        "balance_cash_inr": cash - deposit_cash,
        "collection_fraction": cash / (sv1 + sv2) if sv1 + sv2 else 0,
        "collection_fraction_wave1": g1, "collection_fraction_referral": g2,
        "timing_buckets_wave1": dict(zip(("full_schedule", "whole_fee_at_signing", "very_late"), b1)),
        "timing_buckets_referral": dict(zip(("full_schedule", "whole_fee_at_signing", "very_late"), b2)),
        "cash_target_inr": target, "gap_to_target_inr": cash - target,
        "checks": {"mix_sums_to_100": abs(mix - 1) < 1e-6, "balance_due_not_after_cutoff": v["balance_days"] >= v["cutoff_days"]},
    }


def observed_for_inputs(ev):
    w, c = ev["warm"], ev["cold"]
    return {"w_b2c": w["b2c"], "w_c2p": w["c2p"], "w_p2s": w["p2s"], "c_b2c": c["b2c"], "c_c2p": c["c2p"], "c_p2s": c["p2s"]}


def plan(as_of=None):
    inp = get_inputs()
    ev = evidence(as_of)
    obs = observed_for_inputs(ev)
    for k, o in obs.items():
        inp[k]["observed"] = o
    inp_rows = list(inp.values())
    base, stretch = run_model(inp, ev, "base"), run_model(inp, ev, "stretch")
    return {"as_of": ev["as_of"], "inputs": inp_rows, "evidence": {"warm": ev["warm"], "cold": ev["cold"],
            "warm_supply_brands": ev["warm"]["brands"], "signed_deals_with_dates": len(ev["signing_days_before_event"]),
            "mean_signed_cash_deal_inr": ev["mean_signed_cash_deal"]},
            "base": base, "stretch": stretch, "sensitivity": sensitivity(inp, ev),
            "evidence_key": {"dataset": "Observed in the sponsor dataset", "external": "External source, not verified",
                             "assumption": "Our assumption", "dataset+assumption": "Dataset rate adjusted by our judgement",
                             "plan": "A target we set"}}


# Same method as the workbook's Sensitivity sheet ('points' mode): probabilities move +/-10 percentage points
# (kept within 0-100%), everything else +/-20%; the swing (cash at high minus cash at low) ranks the inputs.
SENS_ITEMS = [  # (key or "deal_size", label, is_probability)
    ("supply_factor", "Warm supply transferability factor", False), ("w_b2c", "Warm: brand to conversation", True),
    ("w_c2p", "Warm: conversation to proposal (meeting to proposal)", True), ("w_p2s", "Warm: proposal to signed", True),
    ("asks", "Introductions asked per sponsor", False), ("intro_success", "Intro success rate", True),
    ("second_degree", "Second-degree factor", True), ("cold_brands", "Cold brands approached", False),
    ("c_p2s", "Cold: proposal to signed", True), ("deal_size", "Average deal size (all tier prices)", False),
    ("deposit_share", "Deposit share of fee", True), ("p_deposit", "P(deposit paid on time)", True),
    ("p_accept", "P(balance accepted before the cutoff)", True), ("p_balance", "P(balance paid on time)", True),
    ("p_late", "P(very-late signer pays in full at signing)", True),
]
PRICE_KEYS = ("price_entry", "price_core", "price_premium")


def sensitivity(inp, ev, side="base", points=0.10, relative=0.20):
    """Rank inputs by the swing in expected cash between a low and a high value (workbook 'points' mode)."""
    def cash_with(key, factor_or_value, is_prob, direction):
        t = {kk: dict(vv) for kk, vv in inp.items()}
        if key == "deal_size":
            for pk in PRICE_KEYS:
                t[pk][side] = t[pk][side] * (1 + direction * relative)
        elif is_prob:
            t[key][side] = min(1.0, max(0.0, t[key][side] + direction * points))
        else:
            t[key][side] = t[key][side] * (1 + direction * relative)
        return run_model(t, ev, side)["expected_cash_inr"]
    out = []
    for key, label, is_prob in SENS_ITEMS:
        lo, hi = cash_with(key, None, is_prob, -1), cash_with(key, None, is_prob, +1)
        ev_label = "assumption" if key == "deal_size" else DEFAULT_INPUTS[key][4]
        out.append({"key": key, "label": label, "evidence": ev_label,
                    "step": "+/-10 points" if is_prob else "+/-20%", "cash_low_inr": round(lo), "cash_high_inr": round(hi),
                    "cash_change_inr": round(hi - lo), "swing_inr": round(abs(hi - lo))})
    out.sort(key=lambda x: -x["swing_inr"])
    for i, x in enumerate(out, 1):
        x["rank"] = i
    return out


# --------------------------------------------------------------------------- in-season projection
STAGE_ORDER = {"prospecting": 0, "contacted": 1, "proposal_sent": 2, "negotiating": 3}


def projection(as_of=None, include_simulated=None):
    """Where the live pipeline lands by the festival: signed now + open deals x win probability."""
    as_of = metrics.norm_as_of(as_of)
    if include_simulated is None:
        include_simulated = metrics.get_setting("include_simulated", "0") == "1"
    inp = get_inputs()
    ev = evidence(as_of)
    con = db.connect()
    try:
        opps = metrics.opp_state(con, as_of)
        pay = metrics.payments_state(con, as_of, include_simulated)
    finally:
        con.close()
    days_left = (metrics.parse(ev["event_start"]) - metrics.parse(as_of)).total_seconds() / 86400
    out = {"as_of": as_of, "days_to_festival": round(days_left, 1)}
    for side in ("base", "stretch"):
        v = {k: inp[k][side] for k in inp}
        model = run_model(inp, ev, side)
        g = model["collection_fraction"]

        def p_win(o):
            grp = o["channel_group"]
            p2s = v["w_p2s"] if grp == "warm" else v["c_p2s"]
            c2p = v["w_c2p"] if grp == "warm" else min(1.0, v["c_c2p"])
            p = p2s if STAGE_ORDER.get(o["stage"], 0) >= 2 else c2p * p2s
            # a deal stuck past the stop threshold, or that cannot close before the festival, is discounted
            if o["days_in_stage"] > metrics.STOP_DAYS:
                p *= 0.5
            if days_left <= 0:
                p = 0.0
            return p
        signed = [o for o in opps if o["stage"] == "partner_confirmed"]
        signed_cash_value = sum(o["confirmed_value"] for o in signed if o["support_type"] == "cash")
        open_cash = [o for o in opps if o["is_open"] and o["support_type"] == "cash"]
        exp_new_deals = sum(p_win(o) for o in open_cash)
        exp_new_value = sum(p_win(o) * (o["proposed_value"] or v["price_core"]) for o in open_cash)
        received = pay["cash_received_inr"] if (pay["has_real_records"] or pay["using_simulated"]) else None
        if received is not None:
            outstanding = max(0.0, signed_cash_value - received)
            proj_cash = received + outstanding * g + exp_new_value * g
            basis = "payments recorded" + (" (SIMULATED)" if pay["using_simulated"] else "") + " + collection assumption on the rest"
        else:
            proj_cash = (signed_cash_value + exp_new_value) * g
            basis = "no payment records: signed and expected value x plan collection fraction (an assumption)"
        out[side] = {
            "signed_deals_now": len(signed), "expected_additional_deals": round(exp_new_deals, 1),
            "projected_deals": round(len(signed) + exp_new_deals, 1),
            "signed_value_now_inr": signed_cash_value, "expected_additional_value_inr": round(exp_new_value),
            "projected_signed_value_inr": round(signed_cash_value + exp_new_value),
            "collection_fraction_used": g, "cash_received_inr": received, "projected_cash_inr": round(proj_cash),
            "cash_target_inr": model["cash_target_inr"], "projected_gap_inr": round(proj_cash - model["cash_target_inr"]),
            "basis": basis,
            "top_open_deals": sorted([{"opp_id": o["opp_id"], "brand_name": o["brand_name"], "stage": o["stage"],
                                       "channel_group": o["channel_group"], "days_in_stage": o["days_in_stage"],
                                       "proposed_value": o["proposed_value"], "p_win": round(p_win(o), 3),
                                       "expected_value_inr": round(p_win(o) * (o["proposed_value"] or 0))}
                                      for o in open_cash], key=lambda x: -x["expected_value_inr"])[:10],
        }
    out["method"] = ("Projected deals = signed now + sum over open cash deals of P(win). P(win) uses the plan's warm or cold "
                     "conversion inputs (proposal stage or later: proposal-to-signed; earlier: conversation-to-proposal x "
                     "proposal-to-signed), halved for deals past 21 days in stage. Projected cash applies the plan's "
                     "collection fraction, an assumption because the dataset has no payments.")
    return out


# --------------------------------------------------------------------------- targets vs actuals
def targets_vs_actuals(as_of=None, include_simulated=None):
    ov = metrics.overview(as_of, include_simulated)
    pl = plan(as_of)
    pj = projection(as_of, include_simulated)
    t = ov["target"] or {}
    k = ov["kpis"]
    rows = [
        {"metric": "Qualified brands", "actual": k["qualified_brands"], "target": t.get("qualified_goal"), "format": "int",
         "source": f"Dataset goal ({t.get('version')})", "projected": None,
         "note": "Met while confirmed deals missed: a weak leading indicator."},
        {"metric": "Confirmed deals", "actual": k["signed_deals"], "target": t.get("confirmed_goal"), "format": "int",
         "source": f"Dataset goal ({t.get('version')})", "projected": pj["base"]["projected_deals"],
         "note": "Includes in-kind deals, as the dataset goal does."},
        {"metric": "Signed value (cash deals)", "actual": k["signed_value_inr"], "target": pl["base"]["signed_value_inr"], "format": "inr",
         "source": "Plan model, base", "projected": pj["base"]["projected_signed_value_inr"], "note": "Reported value, not cash."},
        {"metric": "Cash collected by cutoff", "actual": ov["cash"]["received_inr"], "target": pl["base"]["cash_target_inr"], "format": "inr",
         "source": "Plan target, base", "projected": pj["base"]["projected_cash_inr"],
         "note": ov["cash"]["note"] + " Projection uses the plan collection assumption."},
    ]
    for r in rows:
        a, tg = r["actual"], r["target"]
        r["attainment"] = (a / tg) if (a is not None and tg) else None
        r["status"] = "nodata" if a is None else ("scale" if tg and a >= tg else ("change" if tg and a >= 0.8 * tg else "stop"))
    return {"as_of": ov["as_of"], "rows": rows, "stretch_cash_target_inr": pl["stretch"]["cash_target_inr"]}


# --------------------------------------------------------------------------- targets editing (new version, as-of stamped)
def set_targets(qualified_goal=None, confirmed_goal=None):
    as_of = metrics.norm_as_of(None)
    con = db.connect()
    try:
        cur = metrics.target_state(con, as_of) or {"qualified_goal": 0, "confirmed_goal": 0}
        q = float(cur["qualified_goal"] if qualified_goal in (None, "") else qualified_goal)
        c = float(cur["confirmed_goal"] if confirmed_goal in (None, "") else confirmed_goal)
        if q < 0 or c < 0:
            raise ValueError("goals cannot be negative")
        con.execute("INSERT INTO targets (effective_at, qualified_goal, confirmed_goal, version, source) VALUES (?,?,?,?, 'app')",
                    (as_of, q, c, f"Edited in app ({db.now_str()})"))
        db.log(con, "user", "target_update", f"qualified goal {q:.0f}, confirmed goal {c:.0f}, effective {as_of}")
        con.commit()
    finally:
        con.close()


def dumps(x):
    return json.dumps(x, default=str)


_ = dt  # keep import for type hints in callers
