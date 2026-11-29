"""SQLite storage: imports the sponsor workbook (deduplicated by stable ID) and holds
the app's own tables (bets, tasks, payments, activity, chat).

Source tables are replaced on every import; app tables survive re-imports.
Timestamps are stored as 'YYYY-MM-DD HH:MM' text (Asia/Kolkata), so text order is time order.
"""
import datetime as dt
import json
import os
import sqlite3
from contextlib import contextmanager

import openpyxl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("RISA_DATA_DIR", os.path.join(ROOT, "data"))
DB_PATH = os.path.join(DATA_DIR, "risa.db")
ORIGINAL_XLSX = os.path.join(ROOT, "data", "sponsor_dataset_original.xlsx")

# sheet -> (table, {source column: db column}, id column used for dedup)
SHEETS = {
    "Event": ("event", {"event_name": "name", "history_start": "history_start", "history_end": "history_end",
                        "event_starts_at": "starts_at", "event_ends_at": "ends_at", "timezone": "timezone",
                        "currency": "currency"}, None),
    "Targets": ("targets", {"effective_at": "effective_at", "qualified_brands_goal": "qualified_goal",
                            "confirmed_partnerships_goal": "confirmed_goal", "target_version": "version"}, None),
    "Brands": ("brands", {"brand_id": "brand_id", "brand_name": "name", "industry": "industry",
                          "owner_name": "owner", "created_at": "created_at"}, "brand_id"),
    "Sponsor contacts": ("contacts", {"contact_id": "contact_id", "contact_name": "name", "job_title": "title",
                                      "brand_id": "brand_id", "created_at": "created_at"}, "contact_id"),
    "Sponsor campaigns": ("campaigns", {"sponsor_campaign_id": "campaign_id", "campaign_name": "name",
                                        "channel": "channel", "objective": "objective", "audience": "audience",
                                        "owner_name": "owner", "planned_start_at": "planned_start",
                                        "planned_end_at": "planned_end", "created_at": "created_at"}, "sponsor_campaign_id"),
    "Sponsor interactions": ("interactions", {"interaction_id": "interaction_id", "brand_id": "brand_id",
                                              "contact_id": "contact_id", "sponsor_campaign_id": "campaign_id",
                                              "channel": "channel", "event_type": "event_type", "outcome": "outcome",
                                              "summary": "summary", "occurred_at": "occurred_at",
                                              "attempt_id": "attempt_id", "origin_interaction_id": "origin_interaction_id"},
                             "interaction_id"),
    "Brand qualification": ("qualification_history", {"history_id": "history_id", "brand_id": "brand_id",
                                                      "qualification_status": "status", "reason": "reason",
                                                      "sponsor_campaign_id": "campaign_id", "effective_at": "effective_at"},
                            "history_id"),
    "Partner opportunities": ("opportunities", {"opportunity_id": "opp_id", "opportunity_name": "name",
                                                "brand_id": "brand_id", "primary_contact_id": "contact_id",
                                                "sponsor_campaign_id": "campaign_id", "support_type": "support_type",
                                                "created_at": "created_at"}, "opportunity_id"),
    "Opportunity history": ("opp_history", {"history_id": "history_id", "opportunity_id": "opp_id", "stage": "stage",
                                            "proposed_value_inr": "proposed_value", "confirmed_value_inr": "confirmed_value",
                                            "owner_name": "owner", "effective_at": "effective_at"}, "history_id"),
    "Sponsor activations": ("activations", {"activation_id": "activation_id", "brand_id": "brand_id",
                                            "opportunity_id": "opp_id", "attendee_campaign_name": "attendee_campaign",
                                            "activation_note": "note", "linked_at": "linked_at"}, "activation_id"),
}

# Warm = relationship-led channels; cold = outbound to strangers. Stored per campaign so it can be edited.
WARM_CAMPAIGNS = {"Warm Partner Introductions", "Partner Interest Form", "Creator Network Referrals"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS event (name TEXT, history_start TEXT, history_end TEXT, starts_at TEXT, ends_at TEXT, timezone TEXT, currency TEXT);
CREATE TABLE IF NOT EXISTS targets (effective_at TEXT, qualified_goal REAL, confirmed_goal REAL, version TEXT, source TEXT DEFAULT 'dataset');
CREATE TABLE IF NOT EXISTS brands (brand_id TEXT PRIMARY KEY, name TEXT, industry TEXT, owner TEXT, created_at TEXT, source TEXT DEFAULT 'dataset');
CREATE TABLE IF NOT EXISTS contacts (contact_id TEXT PRIMARY KEY, name TEXT, title TEXT, brand_id TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS campaigns (campaign_id TEXT PRIMARY KEY, name TEXT, channel TEXT, objective TEXT, audience TEXT,
    owner TEXT, planned_start TEXT, planned_end TEXT, created_at TEXT, channel_group TEXT, source TEXT DEFAULT 'dataset');
CREATE TABLE IF NOT EXISTS interactions (interaction_id TEXT PRIMARY KEY, brand_id TEXT, contact_id TEXT, campaign_id TEXT,
    channel TEXT, event_type TEXT, outcome TEXT, summary TEXT, occurred_at TEXT, attempt_id TEXT, origin_interaction_id TEXT, source TEXT DEFAULT 'dataset');
CREATE TABLE IF NOT EXISTS qualification_history (history_id TEXT PRIMARY KEY, brand_id TEXT, status TEXT, reason TEXT,
    campaign_id TEXT, effective_at TEXT);
CREATE TABLE IF NOT EXISTS opportunities (opp_id TEXT PRIMARY KEY, name TEXT, brand_id TEXT, contact_id TEXT, campaign_id TEXT,
    support_type TEXT, created_at TEXT, source TEXT DEFAULT 'dataset');
CREATE TABLE IF NOT EXISTS opp_history (seq INTEGER PRIMARY KEY AUTOINCREMENT, history_id TEXT UNIQUE, opp_id TEXT, stage TEXT,
    proposed_value REAL, confirmed_value REAL, owner TEXT, effective_at TEXT, source TEXT DEFAULT 'dataset', note TEXT);
CREATE TABLE IF NOT EXISTS activations (activation_id TEXT PRIMARY KEY, brand_id TEXT, opp_id TEXT, attendee_campaign TEXT,
    note TEXT, linked_at TEXT);
CREATE TABLE IF NOT EXISTS campaign_meta (campaign_id TEXT PRIMARY KEY, status TEXT, budget_inr REAL DEFAULT 0, spent_inr REAL DEFAULT 0,
    target_signed REAL, owner TEXT, notes TEXT, bet_id INTEGER, updated_at TEXT);
CREATE TABLE IF NOT EXISTS plan_inputs (key TEXT PRIMARY KEY, base REAL, stretch REAL, updated_at TEXT);
CREATE TABLE IF NOT EXISTS import_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, file TEXT, report TEXT);

CREATE TABLE IF NOT EXISTS bets (bet_id INTEGER PRIMARY KEY, rank INTEGER, name TEXT, description TEXT, status TEXT,
    owner TEXT, budget_inr REAL, spent_inr REAL, start_week INTEGER, end_week INTEGER, kpi TEXT, kpi_target TEXT,
    cash_at_stake_inr REAL, test TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS tasks (task_id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, detail TEXT, status TEXT DEFAULT 'todo',
    priority TEXT DEFAULT 'medium', owner TEXT, due_date TEXT, bet_id INTEGER, brand_id TEXT, opp_id TEXT,
    created_by TEXT DEFAULT 'user', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS payments (payment_id INTEGER PRIMARY KEY AUTOINCREMENT, opp_id TEXT, kind TEXT, amount_inr REAL,
    due_at TEXT, paid_at TEXT, simulated INTEGER DEFAULT 0, note TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, actor TEXT, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS chat_sessions (session_id TEXT PRIMARY KEY, messages TEXT, display TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS proposals (proposal_id TEXT PRIMARY KEY, session_id TEXT, kind TEXT, payload TEXT, status TEXT, created_at TEXT);
"""

# tables the app can add rows to; re-imports replace only the dataset rows
APP_EXTENDABLE = {"targets", "brands", "campaigns", "interactions", "opportunities"}

SOURCE_TABLES = ["event", "targets", "brands", "contacts", "campaigns", "interactions", "qualification_history",
                 "opportunities", "activations"]

# The five ranked bets from slide 2 (budget = incremental cash spend; cash at stake = share of the base-to-stretch bridge).
SEED_BETS = [
    (1, 1, "Rescue stalled warm brands", "Send the standard 3-tier offer within 7 days to warm brands that had a meeting but no opportunity.",
     "active", "Growth APM", 0, 0, 1, 3, "Meeting to proposal", "70%+", 372000, "Offer to all stalled warm brands in week 1"),
    (2, 2, "Standard tiers and milestone terms", "Rs 50K / 90K / 140K tiers; 50% deposit at signing; balance due 14 days before the festival.",
     "active", "Growth APM", 0, 0, 1, 2, "Deposit paid within 7 days", "85%+", 472000, "Use on every new proposal"),
    (3, 3, "Referral ask at signing", "Ask each signed sponsor for one or two warm introductions.",
     "planned", "Growth APM", 0, 0, 2, 8, "Intros per ask", "30%+", 214000, "Ask the first five signers"),
    (4, 4, "Keep warm supply flowing", "Keep the partner form and creator referrals open; suppress duplicate outreach.",
     "active", "Growth APM", 0, 0, 1, 12, "Duplicate touches", "0", 175000, "Weekly duplicate check"),
    (5, 5, "Capped cold test", "40 brands, capped effort, with a firm checkpoint at week 2-3.",
     "planned", "Growth APM", 0, 0, 2, 3, "Proposals from 40 cold brands", "2+ else stop", 16000, "Week 2-3 checkpoint"),
]


def now_str():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def connect(readonly=False):
    os.makedirs(DATA_DIR, exist_ok=True)
    if readonly:
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)
    else:
        con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


@contextmanager
def tx():
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def _cell(v):
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, dt.date):
        return v.strftime("%Y-%m-%d 00:00")
    if isinstance(v, str):
        s = v.strip()
        # ISO text dates from a CSV-style copy: keep minute precision, drop the offset
        if len(s) >= 16 and s[4] == "-" and s[10] in "T ":
            return s[:10] + " " + s[11:16]
        return s
    return v


def read_workbook(path):
    """Return {table: [row dicts]} plus a cleaning report. Raises ValueError on a bad file."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out, report = {}, {"file": os.path.basename(path), "tables": {}}
    for sheet, (table, cols, idcol) in SHEETS.items():
        if sheet not in wb.sheetnames:
            raise ValueError(f"Sheet '{sheet}' is missing from the workbook")
        rows = [r for r in wb[sheet].iter_rows(values_only=True) if any(c is not None and c != "" for c in r)]
        if not rows:
            raise ValueError(f"Sheet '{sheet}' is empty")
        header = [str(h).strip() if h is not None else "" for h in rows[0]]
        missing = [c for c in cols if c not in header]
        if missing:
            raise ValueError(f"Sheet '{sheet}' is missing columns: {', '.join(missing)}")
        idx = {c: header.index(c) for c in cols}
        seen, recs, dups, blank_ids = set(), [], 0, 0
        for r in rows[1:]:
            rec = {cols[c]: _cell(r[i]) if i < len(r) else None for c, i in idx.items()}
            if idcol:
                key = rec[cols[idcol]]
                if key in (None, ""):
                    blank_ids += 1
                    continue
                if key in seen:
                    dups += 1
                    continue
                seen.add(key)
            recs.append(rec)
        out[table] = recs
        report["tables"][table] = {"raw_rows": len(rows) - 1, "kept": len(recs), "duplicate_ids_removed": dups,
                                   "rows_without_id": blank_ids}
    return out, report


def import_workbook(path):
    data, report = read_workbook(path)
    with tx() as con:
        con.executescript(SCHEMA)
        for t in SOURCE_TABLES:
            if t in APP_EXTENDABLE:
                con.execute(f"DELETE FROM {t} WHERE COALESCE(source,'dataset')='dataset'")
            else:
                con.execute(f"DELETE FROM {t}")
        # dataset history rows are replaced; edits made in the app are kept on top of the new data
        con.execute("DELETE FROM opp_history WHERE source='dataset'")
        for table, recs in data.items():
            if not recs:
                continue
            if table == "opp_history":
                for r in recs:
                    con.execute("INSERT OR REPLACE INTO opp_history (history_id, opp_id, stage, proposed_value, confirmed_value,"
                                " owner, effective_at, source) VALUES (?,?,?,?,?,?,?, 'dataset')",
                                (r["history_id"], r["opp_id"], r["stage"], r["proposed_value"] or 0, r["confirmed_value"] or 0,
                                 r["owner"], r["effective_at"]))
                continue
            if table == "campaigns":
                for r in recs:
                    r["channel_group"] = "warm" if r["name"] in WARM_CAMPAIGNS else "cold"
            if table in APP_EXTENDABLE:
                for r in recs:
                    r["source"] = "dataset"
            keys = list(recs[0].keys())
            con.executemany(f"INSERT OR REPLACE INTO {table} ({','.join(keys)}) VALUES ({','.join('?' * len(keys))})",
                            [tuple(r[k] for k in keys) for r in recs])
        report["app_rows_kept"] = {t: con.execute(f"SELECT COUNT(*) FROM {t} WHERE source='app'").fetchone()[0]
                                   for t in sorted(APP_EXTENDABLE)}
        orphan_app_edits = con.execute("SELECT COUNT(*) FROM opp_history WHERE source='app' AND opp_id NOT IN "
                                       "(SELECT opp_id FROM opportunities)").fetchone()[0]
        report["app_edits_without_matching_opportunity"] = orphan_app_edits
        con.execute("INSERT INTO import_log (at, file, report) VALUES (?,?,?)", (now_str(), report["file"], json.dumps(report)))
        con.execute("INSERT INTO activity (at, actor, action, detail) VALUES (?,?,?,?)",
                    (now_str(), "system", "dataset_import", f"Imported {report['file']}"))
    return report


def init(force_reimport=False):
    with tx() as con:
        con.executescript(SCHEMA)
        if not con.execute("SELECT COUNT(*) FROM bets").fetchone()[0]:
            con.executemany("INSERT INTO bets (bet_id, rank, name, description, status, owner, budget_inr, spent_inr, start_week,"
                            " end_week, kpi, kpi_target, cash_at_stake_inr, test, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            [b + (now_str(),) for b in SEED_BETS])
        has_data = con.execute("SELECT COUNT(*) FROM brands").fetchone()[0]
    if force_reimport or not has_data:
        import_workbook(ORIGINAL_XLSX)


def full_reset():
    """Clean slate: the original dataset and the five seeded bets, with nothing added in the app
    (tasks, campaigns, deals, outreach, payments, targets, plan inputs, settings, chats, activity)."""
    with tx() as con:
        con.executescript(SCHEMA)
        for t in ("tasks", "proposals", "payments", "campaign_meta", "plan_inputs", "settings", "chat_sessions",
                  "activity", "bets"):
            con.execute(f"DELETE FROM {t}")
        con.execute("DELETE FROM opp_history WHERE source='app'")
        for t in sorted(APP_EXTENDABLE):
            con.execute(f"DELETE FROM {t} WHERE source='app'")
        con.execute("DELETE FROM sqlite_sequence WHERE name IN ('tasks', 'payments', 'activity')")  # ids restart at 1
        con.executemany("INSERT INTO bets (bet_id, rank, name, description, status, owner, budget_inr, spent_inr, start_week,"
                        " end_week, kpi, kpi_target, cash_at_stake_inr, test, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        [b + (now_str(),) for b in SEED_BETS])
    report = import_workbook(ORIGINAL_XLSX)
    with tx() as con:
        log(con, "user", "full_reset", "Full reset: original dataset, seeded bets, everything added in the app removed")
    return report


def log(con, actor, action, detail):
    con.execute("INSERT INTO activity (at, actor, action, detail) VALUES (?,?,?,?)", (now_str(), actor, action, detail))
