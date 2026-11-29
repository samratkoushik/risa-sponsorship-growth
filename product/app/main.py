"""FastAPI app: JSON API for the dashboard, task/campaign manager and assistant, plus the static UI."""
import json
import os
import shutil
import tempfile
import uuid

from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import db


def _load_env_file():
    """Read KEY=VALUE lines from product/.env (if present) without overriding real environment variables."""
    path = os.path.join(db.ROOT, ".env")
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env_file()
from . import chat, metrics, plan, storage  # noqa: E402 - these read settings from the environment

STATIC = os.path.join(db.ROOT, "static")
app = FastAPI(title="RISA Sponsorship Command Center")
storage.restore()      # free hosting forgets the disk when it sleeps: bring back the saved copy first
db.init()


@app.middleware("http")
async def save_after_changes(request, call_next):
    writes = request.method in ("POST", "PATCH", "DELETE")
    if writes:
        # pick up edits another instance saved (e.g. during a redeploy) before changing anything here
        await run_in_threadpool(storage.refresh_if_stale)
    response = await call_next(request)
    if writes and response.status_code < 400:
        storage.schedule_backup()
    return response


@app.on_event("shutdown")
def _final_backup():
    storage.backup_now(only_if_dirty=True)   # a copy with no unsaved edits must not overwrite newer saved data

TASK_FIELDS = ("title", "detail", "status", "priority", "owner", "due_date", "bet_id", "brand_id", "opp_id")
BET_FIELDS = ("name", "description", "status", "owner", "budget_inr", "spent_inr", "start_week", "end_week", "kpi",
              "kpi_target", "test")
STAGES = ("prospecting", "contacted", "proposal_sent", "negotiating", "partner_confirmed", "lost", "withdrawn")


def _sim():
    return metrics.get_setting("include_simulated", "0") == "1"


# ------------------------------------------------------------------ settings
@app.get("/api/settings")
def get_settings():
    con = db.connect()
    try:
        ev = dict(con.execute("SELECT * FROM event").fetchone() or {})
        imp = con.execute("SELECT * FROM import_log ORDER BY id DESC LIMIT 1").fetchone()
    finally:
        con.close()
    return {"as_of": metrics.norm_as_of(None), "default_as_of": metrics.DEFAULT_AS_OF, "include_simulated": _sim(),
            "event": ev, "assistant_available": chat.api_available(), "model": chat.model_name(), "ai_provider": chat.provider(),
            "storage": storage.status(),
            "last_import": dict(imp) if imp else None,
            "shared_tooling_budget": float(metrics.get_setting("shared_tooling_budget", "11300")),
            "shared_tooling_spent": float(metrics.get_setting("shared_tooling_spent", "0"))}


@app.post("/api/settings")
def update_settings(body: dict = Body(...)):
    if "as_of" in body:
        v = metrics.norm_as_of(body["as_of"] or metrics.DEFAULT_AS_OF)
        try:
            metrics.parse(v)
        except ValueError:
            raise HTTPException(400, "as_of must be YYYY-MM-DD or YYYY-MM-DD HH:MM")
        metrics.set_setting("as_of", v)
    if "shared_tooling_budget" in body:
        try:
            v = float(body["shared_tooling_budget"])
        except (TypeError, ValueError):
            raise HTTPException(400, "shared_tooling_budget must be a number")
        if v < 0:
            raise HTTPException(400, "shared_tooling_budget cannot be negative")
        metrics.set_setting("shared_tooling_budget", str(v))
    if "shared_tooling_spent" in body:
        try:
            v = float(body["shared_tooling_spent"])
        except (TypeError, ValueError):
            raise HTTPException(400, "shared_tooling_spent must be a number")
        metrics.set_setting("shared_tooling_spent", str(max(v, 0)))
    if "include_simulated" in body:
        metrics.set_setting("include_simulated", "1" if body["include_simulated"] else "0")
    return get_settings()


# ------------------------------------------------------------------ analytics
@app.get("/api/overview")
def api_overview(as_of: str = None):
    return metrics.overview(as_of, _sim())


@app.get("/api/pipeline")
def api_pipeline(as_of: str = None):
    return metrics.pipeline(as_of)


@app.get("/api/campaigns")
def api_campaigns(as_of: str = None):
    return metrics.campaign_table(as_of)


@app.get("/api/bets")
def api_bets(as_of: str = None):
    return metrics.bets_with_progress(as_of)


@app.get("/api/brands")
def api_brands():
    con = db.connect()
    try:
        return [dict(r) for r in con.execute("SELECT brand_id, name FROM brands ORDER BY name")]
    finally:
        con.close()


# ------------------------------------------------------------------ opportunity edits (append a new history version)
@app.post("/api/opportunities/{opp_id}")
def edit_opportunity(opp_id: str, body: dict = Body(...)):
    as_of = metrics.norm_as_of(None)
    con = db.connect()
    try:
        state = {o["opp_id"]: o for o in metrics.opp_state(con, as_of)}
        if opp_id not in state:
            raise HTTPException(404, f"Opportunity {opp_id} does not exist as of {as_of}")
        cur = state[opp_id]
        stage = body.get("stage", cur["stage"])
        if stage not in STAGES:
            raise HTTPException(400, f"stage must be one of {', '.join(STAGES)}")
        try:
            proposed = float(body.get("proposed_value", cur["proposed_value"]) or 0)
            confirmed = float(body.get("confirmed_value", cur["confirmed_value"]) or 0)
        except (TypeError, ValueError):
            raise HTTPException(400, "values must be numbers")
        if proposed < 0 or confirmed < 0:
            raise HTTPException(400, "values cannot be negative")
        if stage == "partner_confirmed" and confirmed == 0:
            confirmed = proposed
        if stage != "partner_confirmed":
            confirmed = 0
        # stamped at the app's as-of moment so it is visible in the current view and never leaks into earlier ones
        con.execute("INSERT INTO opp_history (history_id, opp_id, stage, proposed_value, confirmed_value, owner, effective_at,"
                    " source, note) VALUES (?,?,?,?,?,?,?, 'app', ?)",
                    ("APP-" + uuid.uuid4().hex[:8], opp_id, stage, proposed, confirmed, body.get("owner", cur["owner"]),
                     as_of, body.get("note", "")))
        db.log(con, "user", "opportunity_update",
               f"{opp_id} {cur['stage']} -> {stage}; proposed {cur['proposed_value']:.0f} -> {proposed:.0f}; "
               f"confirmed {cur['confirmed_value']:.0f} -> {confirmed:.0f}")
        con.commit()
    finally:
        con.close()
    return {"ok": True}


# ------------------------------------------------------------------ bets (campaign management)
@app.patch("/api/bets/{bet_id}")
def edit_bet(bet_id: int, body: dict = Body(...)):
    fields = {k: v for k, v in body.items() if k in BET_FIELDS}
    if not fields:
        raise HTTPException(400, "nothing to update")
    for k in ("budget_inr", "spent_inr"):
        if k in fields:
            try:
                fields[k] = float(fields[k])
            except (TypeError, ValueError):
                raise HTTPException(400, f"{k} must be a number")
            if fields[k] < 0:
                raise HTTPException(400, f"{k} cannot be negative")
    if "status" in fields and fields["status"] not in ("planned", "active", "scaled", "changed", "paused", "stopped"):
        raise HTTPException(400, "invalid status")
    with db.tx() as con:
        if not con.execute("SELECT 1 FROM bets WHERE bet_id=?", (bet_id,)).fetchone():
            raise HTTPException(404, "bet not found")
        con.execute(f"UPDATE bets SET {', '.join(k + '=?' for k in fields)}, updated_at=? WHERE bet_id=?",
                    (*fields.values(), db.now_str(), bet_id))
        db.log(con, "user", "bet_update", f"Bet {bet_id}: " + ", ".join(f"{k}={v}" for k, v in fields.items()))
    return {"ok": True}


# ------------------------------------------------------------------ tasks
@app.get("/api/tasks")
def list_tasks():
    con = db.connect()
    try:
        return [dict(r) for r in con.execute(
            "SELECT t.*, b.name AS brand_name, bt.name AS bet_name FROM tasks t LEFT JOIN brands b ON b.brand_id=t.brand_id "
            "LEFT JOIN bets bt ON bt.bet_id=t.bet_id ORDER BY CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, "
            "t.due_date IS NULL, t.due_date, t.task_id")]
    finally:
        con.close()


def _clean_task(body, partial=False):
    t = {k: body.get(k) for k in TASK_FIELDS if k in body}
    if not partial and not str(t.get("title") or "").strip():
        raise HTTPException(400, "title is required")
    if "status" in t and t["status"] not in ("todo", "doing", "done"):
        raise HTTPException(400, "status must be todo, doing or done")
    if "priority" in t and t["priority"] not in ("high", "medium", "low"):
        raise HTTPException(400, "priority must be high, medium or low")
    for k in ("brand_id", "opp_id", "due_date", "owner", "detail"):
        if k in t and t[k] == "":
            t[k] = None
    if "bet_id" in t and t["bet_id"] in ("", None):
        t["bet_id"] = None
    return t


def _create_task(con, t, created_by):
    if t.get("brand_id") and not con.execute("SELECT 1 FROM brands WHERE brand_id=?", (t["brand_id"],)).fetchone():
        raise HTTPException(400, f"unknown brand_id {t['brand_id']}")
    if t.get("opp_id") and not con.execute("SELECT 1 FROM opportunities WHERE opp_id=?", (t["opp_id"],)).fetchone():
        raise HTTPException(400, f"unknown opp_id {t['opp_id']}")
    if t.get("bet_id") and not con.execute("SELECT 1 FROM bets WHERE bet_id=?", (t["bet_id"],)).fetchone():
        raise HTTPException(400, f"unknown bet_id {t['bet_id']}")
    t.setdefault("status", "todo")
    t.setdefault("priority", "medium")
    cols = list(t.keys()) + ["created_by", "created_at", "updated_at"]
    cur = con.execute(f"INSERT INTO tasks ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                      (*t.values(), created_by, db.now_str(), db.now_str()))
    db.log(con, created_by, "task_create", f"#{cur.lastrowid} {t['title']}")
    return cur.lastrowid


@app.post("/api/tasks")
def create_task(body: dict = Body(...)):
    t = _clean_task(body)
    with db.tx() as con:
        tid = _create_task(con, t, "user")
    return {"task_id": tid}


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: int, body: dict = Body(...)):
    t = _clean_task(body, partial=True)
    if not t:
        raise HTTPException(400, "nothing to update")
    with db.tx() as con:
        if not con.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone():
            raise HTTPException(404, "task not found")
        con.execute(f"UPDATE tasks SET {', '.join(k + '=?' for k in t)}, updated_at=? WHERE task_id=?",
                    (*t.values(), db.now_str(), task_id))
        db.log(con, "user", "task_update", f"#{task_id}: " + ", ".join(f"{k}={v}" for k, v in t.items()))
    return {"ok": True}


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int):
    with db.tx() as con:
        r = con.execute("SELECT title FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if not r:
            raise HTTPException(404, "task not found")
        con.execute("DELETE FROM tasks WHERE task_id=?", (task_id,))
        db.log(con, "user", "task_delete", f"#{task_id} {r['title']}")
    return {"ok": True}


# ------------------------------------------------------------------ payments
@app.get("/api/payments")
def list_payments():
    con = db.connect()
    try:
        return [dict(r) for r in con.execute("SELECT p.*, o.name AS opp_name FROM payments p LEFT JOIN opportunities o "
                                             "ON o.opp_id=p.opp_id ORDER BY p.simulated, p.due_at")]
    finally:
        con.close()


@app.post("/api/payments")
def add_payment(body: dict = Body(...)):
    try:
        amount = float(body.get("amount_inr"))
    except (TypeError, ValueError):
        raise HTTPException(400, "amount_inr must be a number")
    if amount <= 0:
        raise HTTPException(400, "amount must be positive")
    if body.get("kind") not in ("deposit", "balance"):
        raise HTTPException(400, "kind must be deposit or balance")
    with db.tx() as con:
        if not con.execute("SELECT 1 FROM opportunities WHERE opp_id=?", (body.get("opp_id"),)).fetchone():
            raise HTTPException(400, "unknown opp_id")
        con.execute("INSERT INTO payments (opp_id, kind, amount_inr, due_at, paid_at, simulated, note, created_at) "
                    "VALUES (?,?,?,?,?,0,?,?)", (body["opp_id"], body["kind"], amount,
                                                 metrics.norm_as_of(body["due_at"]) if body.get("due_at") else None,
                                                 metrics.norm_as_of(body["paid_at"]) if body.get("paid_at") else None,
                                                 body.get("note", ""), db.now_str()))
        db.log(con, "user", "payment_record", f"{body['opp_id']} {body['kind']} Rs {amount:.0f}")
    return {"ok": True}


@app.delete("/api/payments/{payment_id}")
def delete_payment(payment_id: int):
    with db.tx() as con:
        con.execute("DELETE FROM payments WHERE payment_id=?", (payment_id,))
        db.log(con, "user", "payment_delete", f"payment #{payment_id}")
    return {"ok": True}


@app.post("/api/payments/simulate")
def simulate_payments(body: dict = Body(default={})):
    if body.get("clear"):
        with db.tx() as con:
            con.execute("DELETE FROM payments WHERE simulated=1")
            db.log(con, "user", "simulated_payments", "Cleared simulated payments")
        metrics.set_setting("include_simulated", "0")
        return {"ok": True, "generated": 0}
    n = metrics.generate_simulated_payments()
    metrics.set_setting("include_simulated", "1")
    return {"ok": True, "generated": n}


# ------------------------------------------------------------------ dataset
@app.post("/api/dataset/upload")
async def upload_dataset(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(400, "Upload an .xlsx workbook with the same sheets as the sponsor dataset")
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    try:
        shutil.copyfileobj(file.file, tmp)
        tmp.close()
        try:
            report = db.import_workbook(tmp.name)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except Exception as e:  # noqa: BLE001 - corrupt workbooks raise many types
            raise HTTPException(400, f"Could not read the workbook: {e}")
    finally:
        os.unlink(tmp.name)
    report["file"] = file.filename
    return report


@app.post("/api/dataset/reset")
def reset_dataset(body: dict = Body(default={})):
    if body.get("full"):
        return db.full_reset()
    if body.get("clear_app_edits"):
        with db.tx() as con:
            con.execute("DELETE FROM opp_history WHERE source='app'")
            db.log(con, "user", "clear_app_edits", "Removed opportunity edits made in the app")
    return db.import_workbook(db.ORIGINAL_XLSX)


@app.get("/api/activity")
def activity():
    con = db.connect()
    try:
        return [dict(r) for r in con.execute("SELECT * FROM activity ORDER BY id DESC LIMIT 100")]
    finally:
        con.close()


@app.get("/api/dataset/report")
def dataset_report():
    con = db.connect()
    try:
        r = con.execute("SELECT * FROM import_log ORDER BY id DESC LIMIT 1").fetchone()
        counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in db.SOURCE_TABLES + ["opp_history"]}
        app_edits = con.execute("SELECT COUNT(*) FROM opp_history WHERE source='app'").fetchone()[0]
    finally:
        con.close()
    return {"last_import": dict(r) | {"report": json.loads(r["report"])} if r else None, "counts": counts,
            "app_edits": app_edits}


# ------------------------------------------------------------------ assistant
@app.post("/api/chat")
def api_chat(body: dict = Body(...)):
    text = str(body.get("message", "")).strip()
    if not text:
        raise HTTPException(400, "message is required")
    if not chat.api_available():
        raise HTTPException(503, "The assistant needs a free GEMINI_API_KEY (or an ANTHROPIC_API_KEY) on the server. Add it and restart the app.")
    sid = body.get("session_id") or uuid.uuid4().hex
    out = chat.ask(sid, text[:4000], metrics.norm_as_of(None), _sim())
    return {"session_id": sid, **out}


@app.get("/api/chat/{session_id}")
def chat_history(session_id: str):
    _, display = chat.load_session(session_id)
    con = db.connect()
    try:
        status = {r["proposal_id"]: r["status"] for r in con.execute(
            "SELECT proposal_id, status FROM proposals WHERE session_id=?", (session_id,))}
    finally:
        con.close()
    for d in display:
        for p in d.get("proposals", []) or []:
            p["status"] = status.get(p["proposal_id"], "pending")
    return {"session_id": session_id, "messages": display}


@app.post("/api/proposals/{proposal_id}")
def resolve_proposal(proposal_id: str, body: dict = Body(...)):
    action = body.get("action")
    if action not in ("confirm", "dismiss"):
        raise HTTPException(400, "action must be confirm or dismiss")
    with db.tx() as con:
        p = con.execute("SELECT * FROM proposals WHERE proposal_id=?", (proposal_id,)).fetchone()
        if not p:
            raise HTTPException(404, "proposal not found")
        if p["status"] != "pending":
            raise HTTPException(409, f"proposal already {p['status']}")
        payload = json.loads(p["payload"])
        task_id = None
        if action == "confirm":
            edits = {k: v for k, v in (body.get("edits") or {}).items() if k in TASK_FIELDS}
            t = _clean_task({**payload, **edits})
            # drop links the model got wrong rather than failing the user's confirmation
            for k, table, col in (("brand_id", "brands", "brand_id"), ("opp_id", "opportunities", "opp_id"), ("bet_id", "bets", "bet_id")):
                if t.get(k) and not con.execute(f"SELECT 1 FROM {table} WHERE {col}=?", (t[k],)).fetchone():
                    t[k] = None
            task_id = _create_task(con, t, "assistant (confirmed by user)")
        con.execute("UPDATE proposals SET status=? WHERE proposal_id=?", ("confirmed" if action == "confirm" else "dismissed", proposal_id))
        sid = p["session_id"]
    chat.note_to_session(sid, (f"User confirmed proposal {proposal_id}: created task #{task_id} '{payload['title']}'."
                               if action == "confirm" else f"User dismissed proposal {proposal_id} ('{payload['title']}')."))
    return {"ok": True, "task_id": task_id}


# ------------------------------------------------------------------ plan, projection, targets
@app.get("/api/plan")
def api_plan():
    return plan.plan()


@app.post("/api/plan/inputs/{key}")
def api_plan_input(key: str, body: dict = Body(...)):
    try:
        plan.set_input(key, body.get("base"), body.get("stretch"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return plan.plan()


@app.post("/api/plan/reset")
def api_plan_reset():
    plan.reset_inputs()
    return plan.plan()


@app.get("/api/projection")
def api_projection(as_of: str = None):
    return plan.projection(as_of, _sim())


@app.get("/api/targets")
def api_targets(as_of: str = None):
    return plan.targets_vs_actuals(as_of, _sim())


@app.post("/api/targets")
def api_set_targets(body: dict = Body(...)):
    try:
        plan.set_targets(body.get("qualified_goal"), body.get("confirmed_goal"))
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    return plan.targets_vs_actuals(None, _sim())


@app.get("/api/changes")
def api_changes(as_of: str = None, days: int = 7):
    return metrics.period_change(as_of, max(1, min(days, 60)))


# ------------------------------------------------------------------ campaigns (create / edit)
CAMPAIGN_META = ("status", "budget_inr", "spent_inr", "target_signed", "owner", "notes", "bet_id")


@app.post("/api/campaigns")
def create_campaign(body: dict = Body(...)):
    name = str(body.get("name", "")).strip()
    if not name:
        raise HTTPException(400, "name is required")
    group = body.get("channel_group", "warm")
    if group not in ("warm", "cold"):
        raise HTTPException(400, "channel_group must be warm or cold")
    cid = "APP-C" + uuid.uuid4().hex[:6].upper()
    as_of = metrics.norm_as_of(None)
    with db.tx() as con:
        if con.execute("SELECT 1 FROM campaigns WHERE lower(name)=lower(?)", (name,)).fetchone():
            raise HTTPException(400, "a campaign with this name already exists")
        con.execute("INSERT INTO campaigns (campaign_id, name, channel, objective, audience, owner, planned_start, planned_end,"
                    " created_at, channel_group, source) VALUES (?,?,?,?,?,?,?,?,?,?, 'app')",
                    (cid, name, body.get("channel") or "other", body.get("objective") or "", body.get("audience") or "",
                     body.get("owner") or "", metrics.norm_as_of(body["planned_start"]) if body.get("planned_start") else as_of,
                     metrics.norm_as_of(body["planned_end"]) if body.get("planned_end") else None, as_of, group))
        _save_campaign_meta(con, cid, {**{k: body.get(k) for k in CAMPAIGN_META if k in body}, "status": body.get("status") or "planned"})
        db.log(con, "user", "campaign_create", f"{cid} {name} ({group})")
    return {"campaign_id": cid}


def _save_campaign_meta(con, cid, fields):
    clean = {}
    for k, v in fields.items():
        if k in ("budget_inr", "spent_inr", "target_signed"):
            if v in ("", None):
                v = None
            else:
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    raise HTTPException(400, f"{k} must be a number")
                if v < 0:
                    raise HTTPException(400, f"{k} cannot be negative")
        if k == "status" and v not in ("planned", "active", "scaled", "changed", "paused", "stopped", "completed"):
            raise HTTPException(400, "invalid campaign status")
        if k == "bet_id" and v not in ("", None):
            v = int(v)
        clean[k] = v
    con.execute("INSERT OR IGNORE INTO campaign_meta (campaign_id) VALUES (?)", (cid,))
    if clean:
        con.execute(f"UPDATE campaign_meta SET {', '.join(k + '=?' for k in clean)}, updated_at=? WHERE campaign_id=?",
                    (*clean.values(), db.now_str(), cid))


@app.patch("/api/campaigns/{cid}")
def edit_campaign(cid: str, body: dict = Body(...)):
    fields = {k: body[k] for k in CAMPAIGN_META if k in body}
    if not fields and not any(k in body for k in ("planned_end", "objective")):
        raise HTTPException(400, "nothing to update")
    with db.tx() as con:
        if not con.execute("SELECT 1 FROM campaigns WHERE campaign_id=?", (cid,)).fetchone():
            raise HTTPException(404, "campaign not found")
        _save_campaign_meta(con, cid, fields)
        if body.get("objective") is not None:
            con.execute("UPDATE campaigns SET objective=? WHERE campaign_id=?", (body["objective"], cid))
        if body.get("planned_end"):
            con.execute("UPDATE campaigns SET planned_end=? WHERE campaign_id=?", (metrics.norm_as_of(body["planned_end"]), cid))
        db.log(con, "user", "campaign_update", f"{cid}: " + ", ".join(f"{k}={v}" for k, v in body.items()))
    return {"ok": True}


# ------------------------------------------------------------------ new opportunities and outreach (stamped at the as-of)
EVENT_TYPES = ("outreach_sent", "delivered", "replied", "meeting_booked", "meeting_held", "introduction_received", "web_inbound", "opt_out")


def _brand_for(con, body, as_of):
    if body.get("brand_id"):
        if not con.execute("SELECT 1 FROM brands WHERE brand_id=?", (body["brand_id"],)).fetchone():
            raise HTTPException(400, f"unknown brand_id {body['brand_id']}")
        return body["brand_id"]
    name = str(body.get("new_brand_name", "")).strip()
    if not name:
        raise HTTPException(400, "choose a brand or give a new brand name")
    r = con.execute("SELECT brand_id FROM brands WHERE lower(name)=lower(?)", (name,)).fetchone()
    if r:
        return r["brand_id"]
    bid = "APP-B" + uuid.uuid4().hex[:6].upper()
    con.execute("INSERT INTO brands (brand_id, name, industry, owner, created_at, source) VALUES (?,?,?,?,?, 'app')",
                (bid, name, body.get("industry") or "", body.get("owner") or "", as_of))
    db.log(con, "user", "brand_create", f"{bid} {name}")
    return bid


def _stamp(body, as_of):
    ts = metrics.norm_as_of(body["at"]) if body.get("at") else as_of
    if ts > as_of:
        raise HTTPException(400, f"date cannot be after the current as-of moment ({as_of})")
    return ts


@app.post("/api/opportunities")
def create_opportunity(body: dict = Body(...)):
    as_of = metrics.norm_as_of(None)
    stage = body.get("stage", "prospecting")
    if stage not in STAGES:
        raise HTTPException(400, "invalid stage")
    if body.get("support_type", "cash") not in ("cash", "in_kind"):
        raise HTTPException(400, "support_type must be cash or in_kind")
    try:
        value = float(body.get("proposed_value") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "proposed_value must be a number")
    if value < 0:
        raise HTTPException(400, "proposed_value cannot be negative")
    with db.tx() as con:
        if not con.execute("SELECT 1 FROM campaigns WHERE campaign_id=?", (body.get("campaign_id"),)).fetchone():
            raise HTTPException(400, "choose the originating campaign")
        ts = _stamp(body, as_of)
        bid = _brand_for(con, body, ts)
        oid = "APP-O" + uuid.uuid4().hex[:6].upper()
        bname = con.execute("SELECT name FROM brands WHERE brand_id=?", (bid,)).fetchone()["name"]
        con.execute("INSERT INTO opportunities (opp_id, name, brand_id, contact_id, campaign_id, support_type, created_at, source)"
                    " VALUES (?,?,?,?,?,?,?, 'app')", (oid, f"{bname} festival partnership", bid, None, body["campaign_id"],
                                                     body.get("support_type", "cash"), ts))
        con.execute("INSERT INTO opp_history (history_id, opp_id, stage, proposed_value, confirmed_value, owner, effective_at, source, note)"
                    " VALUES (?,?,?,?,?,?,?, 'app', 'created in app')",
                    ("APP-" + uuid.uuid4().hex[:8], oid, stage, value, value if stage == "partner_confirmed" else 0,
                     body.get("owner") or "", ts))
        db.log(con, "user", "opportunity_create", f"{oid} {bname} via {body['campaign_id']} at {stage}, Rs {value:.0f}")
    return {"opp_id": oid, "brand_id": bid}


@app.post("/api/interactions")
def create_interaction(body: dict = Body(...)):
    as_of = metrics.norm_as_of(None)
    et = body.get("event_type")
    if et not in EVENT_TYPES:
        raise HTTPException(400, f"event_type must be one of {', '.join(EVENT_TYPES)}")
    with db.tx() as con:
        camp = con.execute("SELECT channel FROM campaigns WHERE campaign_id=?", (body.get("campaign_id"),)).fetchone()
        if not camp:
            raise HTTPException(400, "choose a campaign")
        ts = _stamp(body, as_of)
        bid = _brand_for(con, body, ts)
        iid = "APP-I" + uuid.uuid4().hex[:6].upper()
        con.execute("INSERT INTO interactions (interaction_id, brand_id, contact_id, campaign_id, channel, event_type, outcome,"
                    " summary, occurred_at, source) VALUES (?,?,?,?,?,?,?,?,?, 'app')",
                    (iid, bid, None, body["campaign_id"], camp["channel"], et, body.get("outcome") or et,
                     body.get("summary") or "Logged in app", ts))
        db.log(con, "user", "interaction_create", f"{iid} {et} for {bid} via {body['campaign_id']}")
    return {"interaction_id": iid, "brand_id": bid}


# ------------------------------------------------------------------ static UI
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))
