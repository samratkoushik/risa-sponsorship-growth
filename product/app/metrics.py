"""Analytics computed live from SQLite, as of a chosen moment (no later record leaks in).

Rules from the dataset guide:
- histories are full-state versions: use the latest version at or before the as-of moment;
- brands, contacts, outreach, qualified brands and deals are different populations;
- reported partnership value is not cash; only payment records count as cash.
"""
import datetime as dt
import hashlib
import statistics

from . import db

OPEN_STAGES = ("prospecting", "contacted", "proposal_sent", "negotiating")
CLOSED_STAGES = ("partner_confirmed", "lost", "withdrawn")
PROPOSAL_STAGES = ("proposal_sent", "negotiating", "partner_confirmed")
DEFAULT_AS_OF = "2025-04-11 23:59"   # end of the day before the festival
STALE_DAYS, STOP_DAYS = 14, 21


# ------------------------------------------------------------------ helpers
def norm_as_of(as_of):
    """'2025-04-11' -> end of that day; full timestamps pass through."""
    if not as_of:
        return get_setting("as_of", DEFAULT_AS_OF)
    as_of = as_of.strip().replace("T", " ")
    if len(as_of) == 10:
        return as_of + " 23:59"
    return as_of[:16]


def get_setting(key, default=None):
    con = db.connect()
    try:
        r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default
    finally:
        con.close()


def set_setting(key, value):
    with db.tx() as con:
        con.execute("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value))


def parse(ts):
    return dt.datetime.strptime(ts[:16], "%Y-%m-%d %H:%M")


def days_between(a, b):
    return round((parse(b) - parse(a)).total_seconds() / 86400, 1)


def week_start(ts):
    d = parse(ts).date()
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


# ------------------------------------------------------------------ core state
def opp_state(con, as_of):
    """Latest version of every opportunity created by as_of, with channel group, stage age and milestones."""
    opps = rows(con, """SELECT o.*, b.name AS brand_name, c.name AS campaign_name, c.channel_group
                        FROM opportunities o LEFT JOIN brands b ON b.brand_id=o.brand_id
                        LEFT JOIN campaigns c ON c.campaign_id=o.campaign_id
                        WHERE o.created_at <= ?""", (as_of,))
    hist = rows(con, "SELECT * FROM opp_history WHERE effective_at <= ? ORDER BY opp_id, effective_at, seq", (as_of,))
    by_opp = {}
    for h in hist:
        by_opp.setdefault(h["opp_id"], []).append(h)
    out = []
    for o in opps:
        versions = by_opp.get(o["opp_id"], [])
        if not versions:
            continue
        last = versions[-1]
        # when did the current stage start (first version of the final run of this stage)
        stage_since = last["effective_at"]
        for v in reversed(versions):
            if v["stage"] != last["stage"]:
                break
            stage_since = v["effective_at"]
        reached = {v["stage"] for v in versions}
        confirmed_at = next((v["effective_at"] for v in versions if v["stage"] == "partner_confirmed"), None)
        proposal_at = next((v["effective_at"] for v in versions if v["stage"] in PROPOSAL_STAGES), None)
        o.update(stage=last["stage"], owner=last["owner"], proposed_value=last["proposed_value"] or 0,
                 confirmed_value=last["confirmed_value"] or 0, last_update=last["effective_at"], stage_since=stage_since,
                 days_in_stage=days_between(stage_since, as_of), age_days=days_between(o["created_at"], as_of),
                 reached_proposal=bool(reached & set(PROPOSAL_STAGES)), proposal_at=proposal_at,
                 confirmed_at=confirmed_at, edited_in_app=any(v["source"] == "app" for v in versions),
                 is_open=last["stage"] in OPEN_STAGES,
                 days_to_sign=days_between(o["created_at"], confirmed_at) if confirmed_at and last["stage"] == "partner_confirmed" else None)
        out.append(o)
    return out


def brand_touch(con, as_of):
    """Per brand: first-touch channel group, groups touched, meeting held, first touch time."""
    ints = rows(con, """SELECT i.brand_id, i.event_type, i.occurred_at, c.channel_group, c.name AS campaign_name
                        FROM interactions i LEFT JOIN campaigns c ON c.campaign_id=i.campaign_id
                        WHERE i.occurred_at <= ? ORDER BY i.occurred_at, i.interaction_id""", (as_of,))
    out = {}
    for i in ints:
        b = out.setdefault(i["brand_id"], {"first_group": i["channel_group"], "first_campaign": i["campaign_name"],
                                           "first_at": i["occurred_at"], "groups": set(), "meeting": False,
                                           "replied": False, "intro": False, "opted_out": False})
        b["groups"].add(i["channel_group"])
        b["meeting"] |= i["event_type"] == "meeting_held"
        b["replied"] |= i["event_type"] == "replied"
        b["intro"] |= i["event_type"] == "introduction_received"
        b["opted_out"] |= i["event_type"] == "opt_out"
    return out


def qualification_state(con, as_of):
    q = rows(con, "SELECT brand_id, status, effective_at FROM qualification_history WHERE effective_at <= ? "
                  "ORDER BY brand_id, effective_at, history_id", (as_of,))
    latest = {}
    for r in q:
        latest[r["brand_id"]] = r["status"]
    return latest


def target_state(con, as_of):
    t = con.execute("SELECT * FROM targets WHERE effective_at <= ? ORDER BY effective_at DESC LIMIT 1", (as_of,)).fetchone()
    return dict(t) if t else None


def payments_state(con, as_of, include_simulated):
    pays = rows(con, "SELECT * FROM payments")
    real = [p for p in pays if not p["simulated"]]
    sim = [p for p in pays if p["simulated"]]
    used = real + (sim if include_simulated else [])
    paid = [p for p in used if p["paid_at"] and p["paid_at"] <= as_of]
    return {"has_real_records": bool(real), "has_simulated_records": bool(sim), "using_simulated": include_simulated and bool(sim),
            "rows": used, "paid": paid, "cash_received_inr": sum(p["amount_inr"] or 0 for p in paid),
            "real_cash_received_inr": sum(p["amount_inr"] or 0 for p in real if p["paid_at"] and p["paid_at"] <= as_of)}


# ------------------------------------------------------------------ overview
def overview(as_of=None, include_simulated=None):
    as_of = norm_as_of(as_of)
    if include_simulated is None:
        include_simulated = get_setting("include_simulated", "0") == "1"
    con = db.connect()
    try:
        ev = dict(con.execute("SELECT * FROM event").fetchone() or {})
        opps = opp_state(con, as_of)
        touch = brand_touch(con, as_of)
        qual = qualification_state(con, as_of)
        target = target_state(con, as_of)
        pay = payments_state(con, as_of, include_simulated)
        brands_total = con.execute("SELECT COUNT(*) FROM brands WHERE created_at <= ?", (as_of,)).fetchone()[0]
        tasks = rows(con, "SELECT status, COUNT(*) n FROM tasks GROUP BY status")
    finally:
        con.close()

    signed = [o for o in opps if o["stage"] == "partner_confirmed"]
    signed_cash = [o for o in signed if o["support_type"] == "cash"]
    signed_inkind = [o for o in signed if o["support_type"] != "cash"]
    open_opps = [o for o in opps if o["is_open"]]
    values = sorted(o["confirmed_value"] for o in signed_cash if o["confirmed_value"])

    # ---- funnel by channel group
    funnel = {}
    for g in ("warm", "cold"):
        bt = {b: t for b, t in touch.items() if t["first_group"] == g}
        go = [o for o in opps if o["channel_group"] == g]
        gs = [o for o in go if o["stage"] == "partner_confirmed"]
        funnel[g] = {"brands_approached": len(bt), "brands_with_meeting": sum(t["meeting"] for t in bt.values()),
                     "opportunities": len(go), "proposals": sum(o["reached_proposal"] for o in go),
                     "signed": len(gs), "signed_value_inr": sum(o["confirmed_value"] for o in gs if o["support_type"] == "cash"),
                     "lost": sum(o["stage"] in ("lost", "withdrawn") for o in go), "open": sum(o["is_open"] for o in go)}
    total_funnel = {k: funnel["warm"][k] + funnel["cold"][k] for k in funnel["warm"]}

    # ---- action lists
    brands_with_opp = {o["brand_id"] for o in opps}
    con = db.connect()
    try:
        names = {r["brand_id"]: r["name"] for r in con.execute("SELECT brand_id, name FROM brands")}
    finally:
        con.close()
    stalled_warm = sorted([{"brand_id": b, "brand_name": names.get(b, b), "first_campaign": t["first_campaign"],
                            "first_touch": t["first_at"]}
                           for b, t in touch.items() if t["first_group"] == "warm" and t["meeting"] and b not in brands_with_opp],
                          key=lambda x: x["first_touch"])
    duplicates = sorted([{"brand_id": b, "brand_name": names.get(b, b), "first_group": t["first_group"]}
                         for b, t in touch.items() if len(t["groups"]) > 1], key=lambda x: x["brand_name"])
    stale = sorted([{k: o[k] for k in ("opp_id", "name", "brand_name", "stage", "days_in_stage", "age_days", "channel_group",
                                       "proposed_value", "campaign_name")}
                    for o in open_opps if o["days_in_stage"] >= STALE_DAYS], key=lambda x: -x["days_in_stage"])

    # ---- weekly series
    weekly = {}
    for o in opps:
        weekly.setdefault(week_start(o["created_at"]), {"created": 0, "signed": 0, "signed_value_inr": 0})["created"] += 1
        if o["confirmed_at"] and o["stage"] == "partner_confirmed":
            w = weekly.setdefault(week_start(o["confirmed_at"]), {"created": 0, "signed": 0, "signed_value_inr": 0})
            w["signed"] += 1
            w["signed_value_inr"] += o["confirmed_value"] if o["support_type"] == "cash" else 0
    weekly_list = [{"week": k, **v} for k, v in sorted(weekly.items())]

    stage_counts = {}
    for o in opps:
        stage_counts[o["stage"]] = stage_counts.get(o["stage"], 0) + 1

    cash = {"status": "known" if pay["has_real_records"] else ("simulated" if pay["using_simulated"] else "unknown"),
            "received_inr": pay["cash_received_inr"] if (pay["has_real_records"] or pay["using_simulated"]) else None,
            "real_received_inr": pay["real_cash_received_inr"] if pay["has_real_records"] else None,
            "includes_simulated": pay["using_simulated"],
            "note": ("No payment records exist, so actual cash collected is unknown. Signed value is not cash."
                     if not pay["has_real_records"] and not pay["using_simulated"] else
                     "Includes SIMULATED payments for demonstration; not real bank receipts." if pay["using_simulated"] else
                     "From payment records entered in the app.")}

    result = {
        "as_of": as_of, "event": ev,
        "days_to_festival": round((parse(ev["starts_at"]) - parse(as_of)).total_seconds() / 86400, 1) if ev else None,
        "kpis": {
            "brands_in_dataset": brands_total, "brands_approached": len(touch),
            "qualified_brands": sum(1 for s in qual.values() if s == "qualified"),
            "opportunities": len(opps), "open_opportunities": len(open_opps),
            "open_pipeline_value_inr": sum(o["proposed_value"] for o in open_opps if o["support_type"] == "cash"),
            "signed_deals": len(signed), "signed_cash_deals": len(signed_cash), "signed_inkind_deals": len(signed_inkind),
            "signed_value_inr": sum(o["confirmed_value"] for o in signed_cash),
            "inkind_value_inr_memo": sum(o["confirmed_value"] for o in signed_inkind),
            "median_deal_inr": statistics.median(values) if values else None,
            "mean_deal_inr": round(statistics.mean(values)) if values else None,
            "median_days_to_sign": statistics.median([o["days_to_sign"] for o in signed if o["days_to_sign"] is not None])
            if signed else None,
            "stale_open_deals": len(stale),
        },
        "target": target and {"version": target["version"], "effective_at": target["effective_at"],
                              "confirmed_goal": target["confirmed_goal"], "qualified_goal": target["qualified_goal"]},
        "cash": cash, "funnel": funnel, "funnel_total": total_funnel, "stage_counts": stage_counts,
        "weekly": weekly_list, "stalled_warm_brands": stalled_warm, "duplicate_outreach": duplicates,
        "stale_deals": stale, "tasks": {t["status"]: t["n"] for t in tasks},
    }
    result["signals"] = signals(result, opps, touch, pay, as_of)
    return result


# ------------------------------------------------------------------ signals (slide 3 thresholds)
def _status(value, green, amber, higher_is_better=True):
    if value is None:
        return "nodata"
    if higher_is_better:
        return "scale" if value >= green else ("change" if value >= amber else "stop")
    return "scale" if value < green else ("change" if value <= amber else "stop")


def signals(ov, opps, touch, pay, as_of):
    out = []
    # 1 meeting -> proposal (brand level, warm and cold together)
    met = [b for b, t in touch.items() if t["meeting"]]
    prop_brands = {o["brand_id"] for o in opps if o["reached_proposal"]}
    rate = len([b for b in met if b in prop_brands]) / len(met) if met else None
    out.append({"group": "Funnel", "signal": "Meeting-to-proposal rate", "value": rate, "format": "pct",
                "detail": f"{len([b for b in met if b in prop_brands])} of {len(met)} brands with a meeting reached a proposal",
                "status": _status(rate, 0.70, 0.55), "rule": "Scale 70%+ | Change 55-70% | Stop under 55%"})
    # 2 days in negotiation
    neg = [o for o in opps if o["stage"] == "negotiating"]
    worst = max((o["days_in_stage"] for o in neg), default=None)
    over14 = sum(o["days_in_stage"] >= STALE_DAYS for o in neg)
    out.append({"group": "Funnel", "signal": "Days in negotiation (longest open deal)", "value": worst, "format": "days",
                "detail": f"{len(neg)} deals negotiating; {over14} at 14+ days",
                "status": "nodata" if worst is None else _status(worst, STALE_DAYS, STOP_DAYS, higher_is_better=False),
                "rule": "Scale under 14 days | Change 14-21: escalate | Stop over 21: move to nurture"})
    # 3 deposit within 7 days of signing
    deposits = [p for p in pay["rows"] if p["kind"] == "deposit" and p["due_at"] and p["due_at"] <= as_of]
    on_time = [p for p in deposits if p["paid_at"] and p["paid_at"] <= p["due_at"]]
    dep_rate = len(on_time) / len(deposits) if deposits else None
    out.append({"group": "Cash", "signal": "Deposit paid within 7 days", "value": dep_rate, "format": "pct",
                "detail": (f"{len(on_time)} of {len(deposits)} deposits due so far paid on time" if deposits else
                           "No payment records: actual cash is unknown") + (" (SIMULATED)" if pay["using_simulated"] else ""),
                "status": _status(dep_rate, 0.85, 0.70), "rule": "Scale 85%+ | Change 70-85% | Stop under 70%",
                "simulated": pay["using_simulated"]})
    # 4 balance accepted before festival: needs contract terms, not in the dataset
    bal = [p for p in pay["rows"] if p["kind"] == "balance"]
    acc = len({p["opp_id"] for p in bal}) / max(1, len({p["opp_id"] for p in pay["rows"] if p["kind"] == "deposit"})) if bal else None
    out.append({"group": "Cash", "signal": "Balance accepted pre-festival", "value": acc, "format": "pct",
                "detail": ("Share of deposit-paying sponsors with a pre-festival balance scheduled" if bal else
                           "Not recorded in the dataset (needs contract terms)") + (" (SIMULATED)" if pay["using_simulated"] else ""),
                "status": _status(acc, 0.60, 0.0), "rule": "Scale 60%+ | Change under 60%: late signers pay in full | no stop rule",
                "simulated": pay["using_simulated"]})
    # 5 cash vs path
    received = ov["cash"]["received_inr"]
    out.append({"group": "Cash", "signal": "Cash vs path to Rs 11.3L", "value": received, "format": "inr",
                "detail": ov["cash"]["note"], "status": "nodata" if received is None else _status(received, 1130000, 1017000),
                "rule": "Scale on/above path | Change 10%+ behind | no stop rule: escalate", "simulated": pay["using_simulated"]})
    # 6 cold channel
    cold = ov["funnel"]["cold"]
    out.append({"group": "Experiments", "signal": "Cold channel signed deals", "value": cold["signed"], "format": "int",
                "detail": f"{cold['signed']} signed of {cold['opportunities']} cold opportunities ({cold['proposals']} reached a proposal)",
                "status": "scale" if cold["signed"] >= 2 else ("change" if cold["signed"] == 1 else "stop"),
                "rule": "Checkpoint at week 2-3: 2+ results to continue, else stop"})
    # 7 referral introductions: introductions are recorded, asks are not
    intros = sum(1 for t in touch.values() if t["intro"])
    out.append({"group": "Experiments", "signal": "Referral intros per ask", "value": None, "format": "pct",
                "detail": f"{intros} brands arrived by introduction; referral asks are not recorded, so the rate is unknown",
                "status": "nodata", "rule": "Scale 30%+ | Change 15-30% | Stop under 15% after 10 asks"})
    return out


# ------------------------------------------------------------------ tables used by the UI
def pipeline(as_of=None):
    as_of = norm_as_of(as_of)
    con = db.connect()
    try:
        opps = opp_state(con, as_of)
        pays = rows(con, "SELECT opp_id, SUM(CASE WHEN paid_at IS NOT NULL AND paid_at <= ? THEN amount_inr ELSE 0 END) paid, "
                         "MAX(simulated) sim FROM payments GROUP BY opp_id", (as_of,))
        tasks = rows(con, "SELECT opp_id, COUNT(*) n FROM tasks WHERE opp_id IS NOT NULL AND status!='done' GROUP BY opp_id")
    finally:
        con.close()
    pmap = {p["opp_id"]: p for p in pays}
    tmap = {t["opp_id"]: t["n"] for t in tasks}
    for o in opps:
        o["paid_inr"] = pmap.get(o["opp_id"], {}).get("paid")
        o["paid_simulated"] = bool(pmap.get(o["opp_id"], {}).get("sim"))
        o["open_tasks"] = tmap.get(o["opp_id"], 0)
        o["flag"] = ("stop" if o["is_open"] and o["days_in_stage"] > STOP_DAYS else
                     "change" if o["is_open"] and o["days_in_stage"] >= STALE_DAYS else "")
    return sorted(opps, key=lambda o: (not o["is_open"], -o["days_in_stage"]))


def campaign_table(as_of=None):
    """Per campaign: funnel, budget and spend (editable), cost per result, health flag and biggest drop-off."""
    as_of = norm_as_of(as_of)
    con = db.connect()
    try:
        camps = rows(con, """SELECT c.*, m.status, m.budget_inr, m.spent_inr, m.target_signed, m.owner AS owner_override,
                             m.notes, m.bet_id FROM campaigns c LEFT JOIN campaign_meta m ON m.campaign_id=c.campaign_id
                             WHERE COALESCE(c.created_at,'') <= ? OR c.source='app'
                             ORDER BY c.channel_group DESC, c.name""", (as_of,))
        touch = brand_touch(con, as_of)
        opps = opp_state(con, as_of)
        sent = rows(con, "SELECT campaign_id, COUNT(*) n FROM interactions WHERE event_type='outreach_sent' AND occurred_at <= ? "
                         "GROUP BY campaign_id", (as_of,))
        touches = rows(con, "SELECT campaign_id, COUNT(*) n FROM interactions WHERE occurred_at <= ? GROUP BY campaign_id", (as_of,))
    finally:
        con.close()
    sent = {x["campaign_id"]: x["n"] for x in sent}
    touches = {x["campaign_id"]: x["n"] for x in touches}
    for c in camps:
        bt = [t for t in touch.values() if t["first_campaign"] == c["name"]]
        co = [o for o in opps if o["campaign_id"] == c["campaign_id"]]
        cs = [o for o in co if o["stage"] == "partner_confirmed"]
        lost = [o for o in co if o["stage"] in ("lost", "withdrawn")]
        c["owner"] = c.pop("owner_override") or c["owner"]
        c["status"] = c["status"] or ("completed" if c["planned_end"] and c["planned_end"] < as_of else "active")
        c["budget_inr"] = c["budget_inr"] or 0
        c["spent_inr"] = c["spent_inr"] or 0
        c.update(outreach_sent=sent.get(c["campaign_id"], 0), interactions=touches.get(c["campaign_id"], 0),
                 first_touch_brands=len(bt), brands_with_meeting=sum(t["meeting"] for t in bt), opportunities=len(co),
                 proposals=sum(o["reached_proposal"] for o in co), signed=len(cs), lost=len(lost),
                 open=sum(o["is_open"] for o in co), stale_open=sum(o["is_open"] and o["days_in_stage"] >= STALE_DAYS for o in co),
                 signed_value_inr=sum(o["confirmed_value"] for o in cs if o["support_type"] == "cash"),
                 open_value_inr=sum(o["proposed_value"] for o in co if o["is_open"] and o["support_type"] == "cash"))
        c["opp_to_signed"] = c["signed"] / c["opportunities"] if c["opportunities"] else None
        c["meeting_rate"] = c["brands_with_meeting"] / c["first_touch_brands"] if c["first_touch_brands"] else None
        c["cost_per_signed_inr"] = c["spent_inr"] / c["signed"] if c["signed"] and c["spent_inr"] else None
        c["cost_per_opportunity_inr"] = c["spent_inr"] / c["opportunities"] if c["opportunities"] and c["spent_inr"] else None
        c["outreach_per_signed"] = c["outreach_sent"] / c["signed"] if c["signed"] else None
        # biggest relative drop between consecutive stages (brands -> meeting -> opportunity -> proposal -> signed)
        steps = [("brands", c["first_touch_brands"]), ("meeting", c["brands_with_meeting"]), ("opportunity", c["opportunities"]),
                 ("proposal", c["proposals"]), ("signed", c["signed"])]
        worst, worst_drop = None, -1.0
        for (a, av), (b, bv) in zip(steps, steps[1:]):
            if av >= 3:
                drop = 1 - min(bv, av) / av
                if drop > worst_drop:
                    worst, worst_drop = f"{a} to {b}", drop
        c["biggest_dropoff"] = worst and {"step": worst, "lost_share": round(worst_drop, 3)}
        # health: judged on outcomes once there is enough volume
        closed = c["signed"] + c["lost"]
        if c["opportunities"] < 3 and c["first_touch_brands"] < 10:
            c["health"], c["health_reason"] = "nodata", "Too little volume to judge yet"
        elif c["signed"] == 0 and (closed >= 3 or c["opportunities"] >= 5):
            c["health"], c["health_reason"] = "stop", f"0 signed from {c['opportunities']} opportunities ({c['stale_open']} stale)"
        elif c["opp_to_signed"] is not None and c["opp_to_signed"] >= 0.5:
            c["health"], c["health_reason"] = "scale", f"{c['signed']} of {c['opportunities']} opportunities signed"
        else:
            c["health"], c["health_reason"] = "change", f"{c['signed']} of {c['opportunities']} signed; biggest drop at {worst}"
        if c["target_signed"]:
            c["target_attainment"] = c["signed"] / c["target_signed"]
    return camps


def period_change(as_of=None, days=7):
    """Last N days vs the N days before: what moved, by channel group."""
    as_of = norm_as_of(as_of)
    end = parse(as_of)
    mid = (end - dt.timedelta(days=days)).strftime("%Y-%m-%d %H:%M")
    start = (end - dt.timedelta(days=2 * days)).strftime("%Y-%m-%d %H:%M")
    con = db.connect()
    try:
        opps = opp_state(con, as_of)
        ints = rows(con, """SELECT i.event_type, i.occurred_at, c.channel_group FROM interactions i
                            LEFT JOIN campaigns c ON c.campaign_id=i.campaign_id WHERE i.occurred_at > ? AND i.occurred_at <= ?""",
                    (start, as_of))
        hist = rows(con, """SELECT h.opp_id, h.stage, h.effective_at, c.channel_group FROM opp_history h
                            JOIN opportunities o ON o.opp_id=h.opp_id LEFT JOIN campaigns c ON c.campaign_id=o.campaign_id
                            WHERE h.effective_at > ? AND h.effective_at <= ?""", (start, as_of))
    finally:
        con.close()

    first = {}
    for r in sorted(hist, key=lambda r: r["effective_at"]):
        first.setdefault((r["opp_id"], r["stage"]), r)   # count each opportunity once per stage reached
    hist = list(first.values())

    def count(pred_rows, lo, hi, key="occurred_at"):
        return sum(1 for r in pred_rows if lo < r[key] <= hi)
    metrics_out = []
    defs = [("Outreach sent", [r for r in ints if r["event_type"] == "outreach_sent"], "occurred_at"),
            ("Replies", [r for r in ints if r["event_type"] == "replied"], "occurred_at"),
            ("Meetings held", [r for r in ints if r["event_type"] == "meeting_held"], "occurred_at"),
            ("Opportunities created", [{"t": o["created_at"], "g": o["channel_group"]} for o in opps], "t"),
            ("Proposals sent", [r for r in hist if r["stage"] == "proposal_sent"], "effective_at"),
            ("Deals confirmed", [r for r in hist if r["stage"] == "partner_confirmed"], "effective_at"),
            ("Deals lost or withdrawn", [r for r in hist if r["stage"] in ("lost", "withdrawn")], "effective_at")]
    for name, rs, key in defs:
        cur, prev = count(rs, mid, as_of, key), count(rs, start, mid, key)
        grp = lambda g: count([r for r in rs if r.get("channel_group", r.get("g")) == g], mid, as_of, key)
        metrics_out.append({"metric": name, "last_period": cur, "previous_period": prev, "change": cur - prev,
                            "last_period_warm": grp("warm"), "last_period_cold": grp("cold")})
    return {"as_of": as_of, "days": days, "period": f"{mid} to {as_of}", "previous": f"{start} to {mid}", "rows": metrics_out}


def bets_with_progress(as_of=None):
    ov = overview(as_of)
    con = db.connect()
    try:
        bets = rows(con, "SELECT * FROM bets ORDER BY rank")
        tasks = rows(con, "SELECT bet_id, status, COUNT(*) n FROM tasks GROUP BY bet_id, status")
    finally:
        con.close()
    sig = {s["signal"]: s for s in ov["signals"]}
    live = {1: sig["Meeting-to-proposal rate"], 2: sig["Deposit paid within 7 days"], 3: sig["Referral intros per ask"],
            5: sig["Cold channel signed deals"]}
    for b in bets:
        t = [x for x in tasks if x["bet_id"] == b["bet_id"]]
        b["tasks_total"] = sum(x["n"] for x in t)
        b["tasks_done"] = sum(x["n"] for x in t if x["status"] == "done")
        if b["bet_id"] == 4:
            n = len(ov["duplicate_outreach"])
            b["live_kpi"] = {"value": n, "format": "int", "status": "scale" if n == 0 else "change",
                             "detail": f"{n} brands touched by both warm and cold outreach"}
        else:
            s = live.get(b["bet_id"])
            b["live_kpi"] = s and {k: s[k] for k in ("value", "format", "status", "detail")}
        if b["bet_id"] == 1:
            b["live_kpi"]["detail"] += f"; {len(ov['stalled_warm_brands'])} warm brands met but have no opportunity"
    return bets


# ------------------------------------------------------------------ simulated payments (demo only)
def generate_simulated_payments():
    """Deterministic demo payments for signed cash deals: 50% deposit due 7 days after signing,
    balance due 14 days before the festival. Flagged simulated=1 everywhere."""
    con = db.connect()
    try:
        ev = dict(con.execute("SELECT * FROM event").fetchone())
        opps = [o for o in opp_state(con, "9999-12-31 23:59") if o["stage"] == "partner_confirmed" and o["support_type"] == "cash"]
        con.execute("DELETE FROM payments WHERE simulated=1")
        bal_due = (parse(ev["starts_at"]) - dt.timedelta(days=14)).strftime("%Y-%m-%d %H:%M")
        n = 0
        for o in opps:
            h = int(hashlib.sha256(o["opp_id"].encode()).hexdigest(), 16)
            signed = parse(o["confirmed_at"])
            dep_due = signed + dt.timedelta(days=7)
            dep_paid = signed + dt.timedelta(days=2 + h % 9)            # 2..10 days: some late
            con.execute("INSERT INTO payments (opp_id, kind, amount_inr, due_at, paid_at, simulated, note, created_at) "
                        "VALUES (?,?,?,?,?,1,?,?)", (o["opp_id"], "deposit", round(o["confirmed_value"] * 0.5),
                                                    dep_due.strftime("%Y-%m-%d %H:%M"), dep_paid.strftime("%Y-%m-%d %H:%M"),
                                                    "SIMULATED demo record", db.now_str()))
            if (h >> 8) % 100 < 70:                                       # ~70% accept a pre-festival balance
                late = (h >> 16) % 100 < 20
                paid = parse(bal_due) + dt.timedelta(days=(3 if late else -2))
                if paid < signed:
                    paid = signed + dt.timedelta(days=3)
                con.execute("INSERT INTO payments (opp_id, kind, amount_inr, due_at, paid_at, simulated, note, created_at) "
                            "VALUES (?,?,?,?,?,1,?,?)", (o["opp_id"], "balance", o["confirmed_value"] - round(o["confirmed_value"] * 0.5),
                                                        bal_due, paid.strftime("%Y-%m-%d %H:%M"), "SIMULATED demo record", db.now_str()))
            n += 1
        db.log(con, "user", "simulated_payments", f"Generated simulated payments for {n} signed cash deals")
        con.commit()
        return n
    finally:
        con.close()
