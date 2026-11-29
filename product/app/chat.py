"""Embedded AI analyst: Claude with tools that read the live SQLite data.

The model never sees a hardcoded answer. Every number comes from a tool call against the
current database (so edits, uploads and the as-of date change the answers). Tasks are only
*proposed* by the model; a person confirms them in the UI before anything is written.
"""
import ast
import json
import operator
import os
import sqlite3
import uuid

import anthropic

from . import db, metrics, plan

CLAUDE_MODEL = os.environ.get("RISA_MODEL", "claude-opus-5-5")
# Free option: Google AI Studio (Gemini). Hydrogen is Google's model for agentic, tool-using work on the free tier.
# Free-tier models, tried in order. 3.5 Flash-Lite answered the demo questions accurately in 2-3 s; the larger
# free models timed out (504) under free-tier load in testing. Each model has its own free per-minute quota, so
# when one is used up (429) or slow (504) the next one answers.
GEMINI_MODELS = [m.strip() for m in os.environ.get(
    "RISA_GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.6-flash,gemini-4-hydrogen").split(",") if m.strip()]
GEMINI_MODEL = GEMINI_MODELS[0]
GEMINI_THINKING = os.environ.get("RISA_GEMINI_THINKING", "LOW").upper()   # LOW measured 5x faster with the same accuracy; MINIMAL / MEDIUM / HIGH also valid
MAX_TOOL_ROUNDS = 12
ROW_CAP = 200

READABLE_TABLES = {"event", "targets", "brands", "contacts", "campaigns", "interactions", "qualification_history",
                   "opportunities", "opp_history", "activations", "bets", "tasks", "payments", "activity", "campaign_meta",
                   "plan_inputs"}

SYSTEM_PROMPT = """You are the analyst inside a sponsorship command center for a college festival. The team's goal is to
maximise sponsorship CASH collected before the festival. You help the user understand the data, diagnose problems,
recommend actions, and turn agreed actions into tasks.

How to work
- Answer only from tool results in this conversation. Call tools before giving any number; never estimate a figure
  you could look up. Prefer get_overview / list_opportunities / get_campaign_performance / get_bets_and_tasks, and use
  run_sql for anything they do not cover. Use calculate for arithmetic you report.
- Every user message starts with an [App state] line giving the as-of moment. Analyse the data as of that moment
  unless the user asks otherwise: the helper tools already apply it; in run_sql, filter timestamps with <= as_of.
- Separate evidence from assumptions in every answer that uses the plan or projection. Each plan input has an
  evidence label: dataset (observed), external (outside source, unverified), assumption (our judgement),
  dataset+assumption (observed rate adjusted by judgement), plan (a target we set). Name the label when you use the
  number, and when an observed value exists, show it next to the assumed one.
- For "will we hit the target", "where will we land" or "what if" questions use get_projection and get_plan_model.
  For a what-if on a plan input, use get_plan_model with overrides (it does not save anything) and compare.
- If the data cannot answer a question, say so plainly, say what record would be needed, and offer the closest
  question the data can answer. Do not guess.
- For "what changed / what did I just do" questions, call get_activity_log (edits people made in the app) and
  get_recent_changes (data trends), then recompute what the user asked; never say nothing changed without checking.
- Money: write rupees in lakh with one decimal (Rs 20.0L; 1L = 100,000) or in thousands below 1L (Rs 90K).
  Tool fields ending in _inr are plain rupee amounts. Percentages with no decimals unless needed.
- Keep answers short and concrete: lead with the answer, then the 2-4 numbers behind it, then a recommendation if
  one is useful. Use the user's follow-up context (earlier questions and answers) when they refer back.
- When you recommend a concrete action and the user would benefit from tracking it, call propose_task. This only
  creates a proposal: tell the user it appears as a card they can confirm or dismiss. Never claim a task was
  created unless a later message says the user confirmed it.

Data rules (from the dataset guide; follow them in every calculation)
- The dataset is synthetic (CampusFest 2025, festival 12-13 Apr 2025; records 15 Jan - 20 Apr 2025, Asia/Kolkata).
  It is observational: describe associations, never claim a channel or campaign caused an outcome.
- Duplicate source rows were removed on import (same stable ID).
- Brands, contacts, outreach attempts, replying brands, qualified brands and confirmed deals are different
  populations. A positive reply is not qualification; qualification is not a deal. Several contacts and
  opportunities can belong to one brand.
- Histories (opp_history, qualification_history) hold full-state versions: use the latest version at or before the
  as-of moment, ordering by effective_at then seq (opp_history) or history_id (qualification_history).
- Confirmed partnership value is a reported amount, NOT cash received. In-kind support is never cash.
- Cash: there are no payment records in the source dataset. Unless the payments table has rows with simulated = 0,
  actual cash collected is UNKNOWN; say so. Rows with simulated = 1 are demo data: always label them SIMULATED.
- Channel groups: warm = Warm Partner Introductions, Partner Interest Form, Creator Network Referrals;
  cold = Brand Discovery Email, Brand Leader LinkedIn, Past Conversation Revival (campaigns.channel_group).
  Brand-level channel = the campaign of the brand's first interaction (first-touch).
- Decision thresholds the team agreed: meeting-to-proposal 70%+ scale, 55-70% change, under 55% stop;
  deals negotiating 14+ days = escalate, 21+ days = move to nurture; deposit paid within 7 days 85%+ scale,
  70-85% change, under 70% stop; cold test needs 2+ results at the week 2-3 checkpoint, else stop.
- The plan's targets: base Rs 11.3L and stretch Rs 23.8L of cash collected by the festival cutoff. These are plan
  targets, not dataset facts.

Database schema for run_sql (SQLite, read-only; timestamps are 'YYYY-MM-DD HH:MM' text)
- event(name, history_start, history_end, starts_at, ends_at, timezone, currency)
- targets(effective_at, qualified_goal, confirmed_goal, version) - goal versions; use the latest effective <= as_of
- brands(brand_id, name, industry, owner, created_at)
- contacts(contact_id, name, title, brand_id, created_at)
- campaigns(campaign_id, name, channel, objective, audience, owner, planned_start, planned_end, created_at, channel_group)
- interactions(interaction_id, brand_id, contact_id, campaign_id, channel, event_type, outcome, summary, occurred_at,
  attempt_id, origin_interaction_id); event_type in outreach_sent, delivered, replied, meeting_booked, meeting_held,
  introduction_received, web_inbound, opt_out
- qualification_history(history_id, brand_id, status, reason, campaign_id, effective_at); status in unreviewed,
  engaged, dormant, qualified, unqualified
- opportunities(opp_id, name, brand_id, contact_id, campaign_id, support_type ['cash'|'in_kind'], created_at)
- opp_history(seq, history_id, opp_id, stage, proposed_value, confirmed_value, owner, effective_at, source, note);
  stage in prospecting, contacted, proposal_sent, negotiating, partner_confirmed, lost, withdrawn;
  source = 'dataset' or 'app' (edits made in this app)
- activations(activation_id, brand_id, opp_id, attendee_campaign, note, linked_at) - association only, not uplift
- campaign_meta(campaign_id, status, budget_inr, spent_inr, target_signed, owner, notes, bet_id, updated_at) - edits
  made in the app to campaigns (budget, spend, status); join to campaigns on campaign_id
- plan_inputs(key, base, stretch, updated_at) - only the plan inputs the user changed; get_plan_model gives all of them
- brands, campaigns, interactions, opportunities and targets have a source column: 'dataset' or 'app' (added in the app)
- bets(bet_id, rank, name, description, status, owner, budget_inr, spent_inr, start_week, end_week, kpi, kpi_target,
  cash_at_stake_inr, test, updated_at) - the team's five ranked growth bets
- tasks(task_id, title, detail, status ['todo'|'doing'|'done'], priority, owner, due_date, bet_id, brand_id, opp_id,
  created_by, created_at, updated_at)
- payments(payment_id, opp_id, kind ['deposit'|'balance'], amount_inr, due_at, paid_at, simulated, note, created_at)
- activity(id, at, actor, action, detail) - audit log of changes made in the app
"""

TOOLS = [
    {"name": "get_overview",
     "description": "Headline metrics as of the app's as-of moment: KPIs (signed deals, signed value, open pipeline, "
                    "qualified brands), target version, cash status (known / simulated / unknown), warm-vs-cold funnel, "
                    "stage counts, weekly created/signed series, the seven decision signals with scale/change/stop status, "
                    "stalled warm brands (meeting but no opportunity), duplicate warm+cold outreach, and stale open deals.",
     "input_schema": {"type": "object", "properties": {
         "as_of": {"type": "string", "description": "Optional 'YYYY-MM-DD' (end of day) or 'YYYY-MM-DD HH:MM'. Omit to use the app's as-of."}},
         "additionalProperties": False}},
    {"name": "list_opportunities",
     "description": "Opportunities with their latest stage as of the as-of moment, channel group, originating campaign, "
                    "proposed and confirmed value, days in current stage, age, open tasks and payments received. Filters are optional.",
     "input_schema": {"type": "object", "properties": {
         "stage": {"type": "string", "description": "Exact stage name to keep, e.g. negotiating"},
         "channel_group": {"type": "string", "enum": ["warm", "cold"]},
         "open_only": {"type": "boolean"},
         "min_days_in_stage": {"type": "number"},
         "brand_name_contains": {"type": "string"},
         "as_of": {"type": "string"},
         "limit": {"type": "integer", "description": "Max rows (default 60)"}},
         "additionalProperties": False}},
    {"name": "get_campaign_performance",
     "description": "Per sponsor-acquisition campaign (dataset and app-created): channel group, status, owner, budget, "
                    "spend, outreach sent, first-touch brands, meetings, opportunities, proposals, signed, lost, stale open "
                    "deals, signed and open value, conversion rates, cost per opportunity / signed deal, biggest drop-off "
                    "stage and a health flag (scale / change / stop / nodata) with its reason.",
     "input_schema": {"type": "object", "properties": {"as_of": {"type": "string"}}, "additionalProperties": False}},
    {"name": "get_plan_model",
     "description": "The plan model (same logic as the strategy workbook): every input with base and stretch values, its "
                    "evidence label and, where the dataset shows it, the live observed value; outputs per scenario (funnel by "
                    "warm / referral / cold, average deal, signed value, expected cash by cutoff, collection fraction, gap to "
                    "the cash target); and a sensitivity ranking of inputs by the swing in cash (workbook method: probabilities +/-10 points, others +/-20%). Pass overrides to run a what-if "
                    "without saving, e.g. {\"p_accept\": {\"base\": 0.4}}.",
     "input_schema": {"type": "object", "properties": {
         "overrides": {"type": "object", "description": "Optional {input_key: {base?: number, stretch?: number}}. Probabilities are 0-1."}},
         "additionalProperties": False}},
    {"name": "get_projection",
     "description": "Where the live pipeline lands by the festival as of the as-of moment: signed deals now, expected "
                    "additional deals and value from open deals (win probability by channel and stage), projected cash and "
                    "gap to the base and stretch cash targets, the open deals with the most expected value, and the method. "
                    "Also returns targets vs actuals (qualified brands, confirmed deals, signed value, cash).",
     "input_schema": {"type": "object", "properties": {"as_of": {"type": "string"}}, "additionalProperties": False}},
    {"name": "get_recent_changes",
     "description": "What moved recently: counts for outreach, replies, meetings, opportunities, proposals, confirmations and "
                    "losses in the last N days vs the N days before, split warm / cold. Use it to explain trends. It does "
                    "NOT list edits people made in the app (stopped campaigns, new tasks, new deals, changed targets or "
                    "inputs): whenever the user asks what changed, also call get_activity_log.",
     "input_schema": {"type": "object", "properties": {"days": {"type": "integer", "description": "Window length, default 7"},
                                                       "as_of": {"type": "string"}}, "additionalProperties": False}},
    {"name": "get_activity_log",
     "description": "The audit log of changes people made in this app (newest first): task, campaign, bet, opportunity, "
                    "outreach, target, plan-input, payment and dataset-import changes, with time, actor and detail. Use it "
                    "for 'what changed' or 'what did I just do' questions, together with get_recent_changes for data trends.",
     "input_schema": {"type": "object", "properties": {"limit": {"type": "integer", "description": "Rows, default 25"}},
                      "additionalProperties": False}},
    {"name": "get_bets_and_tasks",
     "description": "The five ranked growth bets with status, budget, spend, KPI target and live KPI value, the shared "
                    "tooling budget, plus all tasks (open and done) with their links to bets, brands and opportunities.",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "run_sql",
     "description": "Run one read-only SQLite SELECT (or WITH ... SELECT) against the schema in the system prompt. "
                    f"Returns at most {ROW_CAP} rows. Use for questions the other tools do not answer. Remember the "
                    "latest-version rule for history tables and filter by the as-of moment.",
     "input_schema": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"],
                      "additionalProperties": False}},
    {"name": "calculate",
     "description": "Evaluate an arithmetic expression exactly (numbers, + - * / ** %, parentheses, round, min, max, sum, abs).",
     "input_schema": {"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"],
                      "additionalProperties": False}},
    {"name": "propose_task",
     "description": "Propose a task for the team's task board. This does NOT create it: the user sees a card and must "
                    "confirm. Link it to a bet, brand or opportunity when relevant (use real IDs from tool results).",
     "input_schema": {"type": "object", "properties": {
         "title": {"type": "string", "description": "Short imperative title"},
         "detail": {"type": "string", "description": "Why, and what done looks like; cite the numbers behind it"},
         "priority": {"type": "string", "enum": ["high", "medium", "low"]},
         "due_date": {"type": "string", "description": "Optional YYYY-MM-DD"},
         "bet_id": {"type": "integer", "description": "Optional bet_id 1-5"},
         "brand_id": {"type": "string"}, "opp_id": {"type": "string"}, "owner": {"type": "string"}},
         "required": ["title", "detail", "priority"], "additionalProperties": False}},
]

# --------------------------------------------------------------------- tool implementations
_ALLOWED_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
                ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos,
                ast.FloorDiv: operator.floordiv}
_ALLOWED_FUNCS = {"round": round, "min": min, "max": max, "sum": sum, "abs": abs}


def _calc(node):
    if isinstance(node, ast.Expression):
        return _calc(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_OPS:
        right = _calc(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("exponent too large")
        return _ALLOWED_OPS[type(node.op)](_calc(node.left), right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_OPS:
        return _ALLOWED_OPS[type(node.op)](_calc(node.operand))
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_calc(e) for e in node.elts]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _ALLOWED_FUNCS:
        return _ALLOWED_FUNCS[node.func.id](*[_calc(a) for a in node.args])
    raise ValueError("unsupported expression")


def _authorizer(action, arg1, arg2, dbname, source):
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        return sqlite3.SQLITE_OK if (arg1 in READABLE_TABLES or arg1 is None or arg1.startswith("sqlite_")) else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_DENY


def run_sql(sql):
    s = sql.strip().rstrip(";")
    if ";" in s:
        return {"error": "Only one statement is allowed."}
    if not s.lower().startswith(("select", "with")):
        return {"error": "Only SELECT queries are allowed."}
    con = db.connect(readonly=True)
    try:
        con.set_authorizer(_authorizer)
        cur = con.execute(s)
        cols = [d[0] for d in cur.description or []]
        data = cur.fetchmany(ROW_CAP + 1)
        return {"columns": cols, "rows": [list(r) for r in data[:ROW_CAP]], "truncated": len(data) > ROW_CAP}
    except sqlite3.Error as e:
        return {"error": f"SQL error: {e}"}
    finally:
        con.close()


def _trim(ov):
    ov = dict(ov)
    for k in ("stalled_warm_brands", "duplicate_outreach", "stale_deals"):
        items = ov.get(k, [])
        ov[k] = {"count": len(items), "items": items[:15]}
    return ov


def execute_tool(name, args, session_id, app_state):
    as_of = args.get("as_of") or app_state["as_of"]
    if name == "get_overview":
        return _trim(metrics.overview(as_of, app_state["include_simulated"]))
    if name == "list_opportunities":
        opps = metrics.pipeline(as_of)
        if args.get("stage"):
            opps = [o for o in opps if o["stage"] == args["stage"]]
        if args.get("channel_group"):
            opps = [o for o in opps if o["channel_group"] == args["channel_group"]]
        if args.get("open_only"):
            opps = [o for o in opps if o["is_open"]]
        if args.get("min_days_in_stage") is not None:
            opps = [o for o in opps if o["days_in_stage"] >= args["min_days_in_stage"]]
        if args.get("brand_name_contains"):
            q = args["brand_name_contains"].lower()
            opps = [o for o in opps if q in (o["brand_name"] or "").lower()]
        keep = ("opp_id", "name", "brand_id", "brand_name", "campaign_name", "channel_group", "support_type", "stage",
                "proposed_value", "confirmed_value", "created_at", "stage_since", "days_in_stage", "age_days",
                "confirmed_at", "edited_in_app", "open_tasks", "paid_inr", "paid_simulated")
        lim = int(args.get("limit") or 60)
        return {"as_of": metrics.norm_as_of(as_of), "count": len(opps), "rows": [{k: o.get(k) for k in keep} for o in opps[:lim]]}
    if name == "get_campaign_performance":
        return {"as_of": metrics.norm_as_of(as_of), "campaigns": metrics.campaign_table(as_of)}
    if name == "get_plan_model":
        overrides = args.get("overrides") or {}
        if not overrides:
            return plan.plan(as_of)
        inp = plan.get_inputs()
        bad = [k for k in overrides if k not in inp]
        if bad:
            return {"error": f"unknown input keys: {', '.join(bad)}. Valid keys: {', '.join(inp)}"}
        ev = plan.evidence(as_of)
        what_if = {k: dict(v) for k, v in inp.items()}
        for k, o in overrides.items():
            for side in ("base", "stretch"):
                if isinstance(o, dict) and o.get(side) is not None:
                    what_if[k][side] = float(o[side])
        return {"note": "What-if only; nothing was saved.", "overrides": overrides,
                "current": {sd: plan.run_model(inp, ev, sd) for sd in ("base", "stretch")},
                "what_if": {sd: plan.run_model(what_if, ev, sd) for sd in ("base", "stretch")}}
    if name == "get_projection":
        return {"projection": plan.projection(as_of, app_state["include_simulated"]),
                "targets_vs_actuals": plan.targets_vs_actuals(as_of, app_state["include_simulated"])}
    if name == "get_activity_log":
        con = db.connect()
        try:
            rows_ = [dict(r) for r in con.execute("SELECT at, actor, action, detail FROM activity ORDER BY id DESC LIMIT ?",
                                                  (max(1, min(int(args.get("limit") or 25), 100)),))]
        finally:
            con.close()
        return {"note": "Times are real clock time when the change was made; data edits are stamped at the app's as-of moment.",
                "changes": rows_}
    if name == "get_recent_changes":
        return metrics.period_change(as_of, int(args.get("days") or 7))
    if name == "get_bets_and_tasks":
        con = db.connect()
        try:
            tasks = [dict(r) for r in con.execute("SELECT * FROM tasks ORDER BY status, task_id")]
        finally:
            con.close()
        return {"bets": metrics.bets_with_progress(app_state["as_of"]), "tasks": tasks,
                "shared_tooling": {"budget_inr": float(metrics.get_setting("shared_tooling_budget", "11300")),
                                   "spent_inr": float(metrics.get_setting("shared_tooling_spent", "0")),
                                   "note": "Hosting, domain and email shared by all bets; each bet's own budget is incremental cash spend."}}
    if name == "run_sql":
        return run_sql(args.get("sql", ""))
    if name == "calculate":
        try:
            return {"result": _calc(ast.parse(args.get("expression", ""), mode="eval"))}
        except Exception as e:  # noqa: BLE001 - report any parse/eval problem back to the model
            return {"error": f"Could not evaluate: {e}"}
    if name == "propose_task":
        if not str(args.get("title", "")).strip():
            return {"error": "title is required"}
        pid = uuid.uuid4().hex[:10]
        payload = {k: args.get(k) for k in ("title", "detail", "priority", "due_date", "bet_id", "brand_id", "opp_id", "owner")}
        with db.tx() as con:
            con.execute("INSERT INTO proposals (proposal_id, session_id, kind, payload, status, created_at) VALUES (?,?,?,?,?,?)",
                        (pid, session_id, "task", json.dumps(payload), "pending", db.now_str()))
        return {"proposal_id": pid, "status": "pending_user_confirmation",
                "note": "Shown to the user as a card. It is not a task until the user confirms."}
    return {"error": f"Unknown tool {name}"}


# --------------------------------------------------------------------- conversation storage
def load_session(session_id):
    con = db.connect()
    try:
        r = con.execute("SELECT messages, display FROM chat_sessions WHERE session_id=?", (session_id,)).fetchone()
    finally:
        con.close()
    if not r:
        return [], []
    return json.loads(r["messages"]), json.loads(r["display"])


def save_session(session_id, messages, display):
    with db.tx() as con:
        con.execute("INSERT INTO chat_sessions (session_id, messages, display, updated_at) VALUES (?,?,?,?) "
                    "ON CONFLICT(session_id) DO UPDATE SET messages=excluded.messages, display=excluded.display, "
                    "updated_at=excluded.updated_at", (session_id, json.dumps(messages), json.dumps(display), db.now_str()))


def provider():
    """Which AI service answers: RISA_AI_PROVIDER if set, else whichever key is configured (Gemini first: free)."""
    p = os.environ.get("RISA_AI_PROVIDER", "").strip().lower()
    if p in ("gemini", "claude"):
        return p
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini"
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return "claude"
    return None


def api_available():
    return provider() is not None


def model_name():
    return {"gemini": GEMINI_MODEL, "claude": CLAUDE_MODEL}.get(provider(), "none")


_clients = {}


def client():
    if "claude" not in _clients:
        _clients["claude"] = anthropic.Anthropic()
    return _clients["claude"]


def gemini_client():
    if "gemini" not in _clients:
        from google import genai
        from google.genai import types
        # The SDK's default retries a quota error (429) up to 5 times with backoff of up to 60 s, which made
        # answers take a minute or hang. Retry only brief server errors once; a 429 switches to the fallback model.
        _clients["gemini"] = genai.Client(http_options=types.HttpOptions(
            timeout=45_000, retry_options=types.HttpRetryOptions(attempts=2, initial_delay=1.0, max_delay=4.0,
                                                                 http_status_codes=[500, 502, 503, 504])))
    return _clients["gemini"]


def note_to_session(session_id, text):
    """Record a UI event (e.g. task confirmed) so the model knows about it on the next turn."""
    messages, display = load_session(session_id)
    display.append({"role": "event", "text": text})
    save_session(session_id, messages, display)
    with db.tx() as con:
        con.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, '')", (f"pending_note:{session_id}",))
        cur = con.execute("SELECT value FROM settings WHERE key=?", (f"pending_note:{session_id}",)).fetchone()["value"]
        con.execute("UPDATE settings SET value=? WHERE key=?", ((cur + "\n" + text).strip(), f"pending_note:{session_id}"))


def _pop_notes(session_id):
    with db.tx() as con:
        r = con.execute("SELECT value FROM settings WHERE key=?", (f"pending_note:{session_id}",)).fetchone()
        con.execute("DELETE FROM settings WHERE key=?", (f"pending_note:{session_id}",))
    return r["value"] if r and r["value"] else ""


def _run_tool(name, args, session_id, app_state, tool_log, proposals):
    try:
        out = execute_tool(name, args, session_id, app_state)
    except Exception as e:  # noqa: BLE001 - surface tool failures to the model instead of crashing the turn
        out = {"error": f"Tool failed: {e}"}
    if name == "propose_task" and "proposal_id" in out:
        proposals.append({"proposal_id": out["proposal_id"], **args})
    tool_log.append({"tool": name, "input": args, "ok": "error" not in out})
    return out


def ask(session_id, user_text, as_of, include_simulated):
    stored, display = load_session(session_id)
    prov = provider()
    # history is stored per provider; switching provider starts a fresh model context (the visible chat stays)
    if isinstance(stored, dict) and stored.get("provider") == prov:
        history = stored["history"]
    elif isinstance(stored, list) and stored and prov == "claude":
        history = stored                      # sessions saved before provider support were Claude
    else:
        history = []
        if stored:
            display.append({"role": "event", "text": "AI provider changed; earlier answers stay visible but are not carried into the new model's memory."})
    app_state = {"as_of": metrics.norm_as_of(as_of), "include_simulated": include_simulated}
    notes = _pop_notes(session_id)
    state_line = (f"[App state] as_of={app_state['as_of']} (end of the selected day, Asia/Kolkata); "
                  f"simulated payments {'INCLUDED and must be labelled SIMULATED' if include_simulated else 'excluded'}.")
    if notes:
        state_line += f"\n[Since your last reply] {notes}"
    prompt = f"{state_line}\n\n{user_text}"
    display.append({"role": "user", "text": user_text})
    tool_log, proposals = [], []
    loop = _ask_gemini if prov == "gemini" else _ask_claude
    history, final_text = loop(history, prompt, session_id, app_state, tool_log, proposals)
    display.append({"role": "assistant", "text": final_text, "tools": tool_log, "proposals": proposals})
    save_session(session_id, {"provider": prov, "history": history}, display)
    return {"text": final_text, "tools": tool_log, "proposals": proposals}


# --------------------------------------------------------------------- Claude (Anthropic) loop
def _blocks(content):
    # Echo every block back unchanged (thinking, fallback, tool_use, text) - append-only history.
    return [b.model_dump(exclude_none=True) for b in content]


def _ask_claude(messages, prompt, session_id, app_state, tool_log, proposals):
    messages = list(messages) + [{"role": "user", "content": prompt}]
    final_text = ""
    for _ in range(MAX_TOOL_ROUNDS):
        try:
            resp = client().beta.messages.create(
                model=CLAUDE_MODEL, max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                output_config={"effort": "medium"},
                cache_control={"type": "ephemeral"},
                system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
                tools=TOOLS, messages=messages)
        except anthropic.AuthenticationError:
            final_text = "The assistant is not connected: the Anthropic API key is missing or invalid."
            break
        except anthropic.RateLimitError:
            final_text = "The assistant is rate-limited right now. Please try again in a minute."
            break
        except anthropic.APIStatusError as e:
            final_text = f"The assistant hit an API error ({e.status_code}). Please try again."
            break
        except anthropic.APIConnectionError:
            final_text = "The assistant could not reach the Anthropic API (network error)."
            break
        if resp.stop_reason == "refusal":
            final_text = "The model declined to answer this request. Try rephrasing the question."
            break
        messages.append({"role": "assistant", "content": _blocks(resp.content)})
        if resp.stop_reason == "pause_turn":
            continue
        uses = [b for b in resp.content if b.type == "tool_use"]
        text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
        if not uses:
            final_text = text or final_text
            if resp.stop_reason == "max_tokens":
                final_text += "\n\n(Answer cut short: it hit the length limit.)"
            break
        results = []
        for u in uses:
            out = _run_tool(u.name, dict(u.input or {}), session_id, app_state, tool_log, proposals)
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": json.dumps(out, default=str)[:60000],
                            **({"is_error": True} if "error" in out else {})})
        messages.append({"role": "user", "content": results})
    else:
        final_text = final_text or "I stopped after too many tool calls without reaching an answer. Please narrow the question."
    # keep the stored history valid for the next turn
    if messages[-1]["role"] == "user" and isinstance(messages[-1]["content"], list):
        messages.append({"role": "assistant", "content": [{"type": "text", "text": final_text or "(no answer)"}]})
    elif messages[-1]["role"] == "user":
        messages.pop()   # the request failed before any reply; drop the unanswered turn so roles keep alternating
    return messages, final_text


# --------------------------------------------------------------------- Gemini (Google AI Studio, free tier) loop
def _gemini_config():
    from google.genai import types
    decls = [types.FunctionDeclaration(name=t["name"], description=t["description"], parameters_json_schema=t["input_schema"])
             for t in TOOLS]
    return types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT, tools=[types.Tool(function_declarations=decls)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True), max_output_tokens=8192,
        thinking_config=types.ThinkingConfig(thinking_level=GEMINI_THINKING) if GEMINI_THINKING else None)


def _ask_gemini(history, prompt, session_id, app_state, tool_log, proposals):
    from google.genai import errors, types
    contents = [types.Content.model_validate(c) for c in history]
    start_len = len(contents)
    contents.append(types.Content(role="user", parts=[types.Part(text=prompt)]))
    config, final_text = _gemini_config(), ""
    chain = list(GEMINI_MODELS)
    model = chain.pop(0)
    for _ in range(MAX_TOOL_ROUNDS):
        try:
            resp = gemini_client().models.generate_content(model=model, contents=contents, config=config)
        except errors.ClientError as e:
            if e.code in (404, 429) and chain:
                # 404: model not available to this key; 429: its free quota is used up -> next free model
                model = chain.pop(0)
                continue
            final_text = {429: "The free AI quota is used up for this minute. Please wait about a minute and ask again.",
                          400: f"The AI request was rejected ({e.message}).",
                          401: "The assistant is not connected: the Gemini API key is missing or invalid.",
                          403: "The assistant is not connected: the Gemini API key is missing or invalid."}.get(
                e.code, f"The AI service returned an error ({e.code}). Please try again.")
            break
        except errors.ServerError:
            if chain:                            # 503/504 under free-tier load -> next free model
                model = chain.pop(0)
                continue
            final_text = "The AI service is busy right now. Please try again in a moment."
            break
        except Exception as e:  # noqa: BLE001 - network problems surface as a readable message
            final_text = f"The assistant could not reach Gemini ({type(e).__name__})."
            break
        cand = resp.candidates[0] if resp.candidates else None
        if cand is None or cand.content is None:
            final_text = "The model did not return an answer for this request. Try rephrasing the question."
            break
        contents.append(cand.content)            # keep the model turn whole: thought signatures must be returned as received
        calls = [p.function_call for p in (cand.content.parts or []) if p.function_call]
        if not calls:
            final_text = "".join(p.text for p in (cand.content.parts or []) if p.text and not p.thought).strip()
            reason = str(cand.finish_reason or "")
            if "MAX_TOKENS" in reason:
                final_text += "\n\n(Answer cut short: it hit the length limit.)"
            elif not final_text:
                final_text = "The model returned no text. Try rephrasing the question."
            break
        parts = []
        for fc in calls:
            args = dict(fc.args or {})
            out = _run_tool(fc.name, args, session_id, app_state, tool_log, proposals)
            payload = json.loads(json.dumps(out, default=str)[:60000]) if len(json.dumps(out, default=str)) <= 60000 \
                else {"truncated_json": json.dumps(out, default=str)[:60000]}
            parts.append(types.Part(function_response=types.FunctionResponse(id=fc.id, name=fc.name, response={"result": payload})))
        contents.append(types.Content(role="user", parts=parts))   # all results together, in call order
    else:
        final_text = final_text or "I stopped after too many tool calls without reaching an answer. Please narrow the question."
    if contents[-1].role == "user":
        if len(contents) == start_len + 1:
            contents.pop()                       # failed before any reply: drop the unanswered question
        else:
            contents.append(types.Content(role="model", parts=[types.Part(text=final_text or "(no answer)")]))
    return [c.model_dump(mode="json", exclude_none=True) for c in contents], final_text
