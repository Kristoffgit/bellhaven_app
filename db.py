#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Mon Dec 14 17:48:31 2026

@author: kristoffoliphant
"""

"""
Review queue storage (SQLite). Remembers every proposal and its decision,
so re-running the pipeline never re-proposes something already decided.
"""
import json
import sqlite3
from datetime import datetime
from config import DB_PATH


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row          # rows behave like dicts
    conn.execute("""
        CREATE TABLE IF NOT EXISTS proposals (
            key          TEXT PRIMARY KEY,
            action       TEXT,
            account_id   TEXT,
            account_name TEXT,
            community    TEXT,
            changes      TEXT,                 -- JSON
            evidence     TEXT,
            status       TEXT DEFAULT 'pending',  -- pending / approved / rejected
            result       TEXT DEFAULT '',      -- what happened on write-back
            created_at   TEXT,
            decided_at   TEXT
        )""")
    return conn


def make_key(p):
    """Same proposal on a later run -> same key."""
    target = p["account_id"] or p["community"]
    return f"{p['action']}|{target}|{json.dumps(p['changes'], sort_keys=True)}"


def save_proposals(proposals):
    """Insert new proposals; skip any already stored (pending or decided).
    Returns how many were new."""
    conn = connect()
    before = conn.total_changes
    now = datetime.now().isoformat(timespec="seconds")
    for p in proposals:
        conn.execute(
            "INSERT OR IGNORE INTO proposals "
            "(key, action, account_id, account_name, community, changes, evidence, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (make_key(p), p["action"], p["account_id"], p["account_name"],
             p["community"], json.dumps(p["changes"]), p["evidence"], now))
    conn.commit()
    new = conn.total_changes - before
    conn.close()
    return new


def get_proposals(status="pending"):
    conn = connect()
    rows = conn.execute("SELECT * FROM proposals WHERE status = ? ORDER BY created_at, action",
                        (status,)).fetchall()
    conn.close()
    return [{**dict(r), "changes": json.loads(r["changes"])} for r in rows]


def decide(key, status, result=""):
    """Record a reviewer's decision (approved / rejected) and what happened."""
    conn = connect()
    conn.execute("UPDATE proposals SET status = ?, result = ?, decided_at = ? WHERE key = ?",
                 (status, result, datetime.now().isoformat(timespec="seconds"), key))
    conn.commit()
    conn.close()
    
def reopen(key):
    """Put a rejected proposal back in the queue. Only rejections can be
    reopened, because they never wrote anything to the CRM."""
    conn = connect()
    conn.execute("UPDATE proposals SET status = 'pending', result = '', decided_at = NULL "
                 "WHERE key = ? AND status = 'rejected'", (key,))
    conn.commit()
    conn.close()