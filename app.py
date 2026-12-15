#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Mon Dec 14 18:46:46 2026

@author: kristoffoliphant
"""

# Review app: shows each pending proposal with its evidence.
# Approve writes the change to the CRM; Reject only records the decision.
# Run from Terminal:  streamlit run app.py

import streamlit as st
from crm import get_all_accounts, update_account, create_account
from db import get_proposals, decide, reopen

ACTION_LABELS = {
    "update": "Update account",
    "create": "Create new account",
    "chow": "CHOW: new account + link old",
    "chow_link": "Link old account to current (CHOW)",
    "duplicate": "Mark duplicate",
    "flag": "Flag for review",
}
LINK_FIELDS = ("parent_id", "duplicate_of_account", "chow_current_account")


@st.cache_data(ttl=60)
def crm_snapshot():
    """Current CRM accounts by id (refreshed after every approval)."""
    return {a["account_id"]: a for a in get_all_accounts()}


def show(field, value, crm):
    """Show account ids with their names so the reviewer can read them."""
    if field in LINK_FIELDS and value in crm:
        return f"{crm[value]['name']} ({value})"
    return str(value)


def new_id(response):
    """Pull the new account's id out of the API's create response."""
    return response.get("account_id") or response.get("account", {}).get("account_id")


def apply(p):
    """Write one approved proposal to the CRM; return a short description."""
    if p["action"] == "create":
        created = new_id(create_account(p["changes"]))
        return f"Created account {created}."
    if p["action"] == "chow":
        created = new_id(create_account(p["changes"]))
        update_account(p["account_id"], {"chow_current_account": created})
        return (f"Created {created} under Bellhaven; old account {p['account_id']} "
                f"left unchanged except chow_current_account -> {created}.")
    update_account(p["account_id"], p["changes"])
    return f"Updated {p['account_id']}: {', '.join(p['changes'])}."


st.set_page_config(page_title="Bellhaven Review Queue", layout="wide")
st.title("Bellhaven CRM review queue")

if "message" in st.session_state:                  # result of the last click
    st.success(st.session_state.pop("message"))

pending = get_proposals("pending")
crm = crm_snapshot()
actions = sorted({p["action"] for p in pending})
chosen = st.sidebar.multiselect("Show actions", actions, default=actions)
st.caption(f"{len(pending)} pending proposals. Nothing is written to the CRM until you click Approve.")

for p in [p for p in pending if p["action"] in chosen]:
    with st.container(border=True):
        st.subheader(f"{ACTION_LABELS[p['action']]} · {p['account_name']}")
        current = crm.get(p["account_id"], {})
        st.table([{"Field": f,
                   "Current": show(f, current.get(f, ""), crm) if current else "(new account)",
                   "Proposed": show(f, v, crm)}
                  for f, v in p["changes"].items()])
        st.markdown(f"**Evidence:** {p['evidence'].replace('$', '&#36;')}")

        approve, reject, _ = st.columns([1, 1, 6])
        if approve.button("Approve", key="approve" + p["key"], type="primary"):
            try:
                result = apply(p)
                decide(p["key"], "approved", result)
                crm_snapshot.clear()
                st.session_state["message"] = f"Approved: {result}"
            except Exception as e:
                st.session_state["message"] = f"Write FAILED, still pending: {e}"
            st.rerun()
        if reject.button("Reject", key="reject" + p["key"]):
            decide(p["key"], "rejected", "Rejected by reviewer.")
            st.session_state["message"] = f"Rejected: {p['account_name']}"
            st.rerun()

with st.expander("Decision history"):
    for d in get_proposals("approved") + get_proposals("rejected"):
        status, name, result, button = st.columns([1, 4, 5, 1])
        status.write(d["status"])
        name.write(f"{ACTION_LABELS[d['action']]} · {d['account_name']}")
        result.write(d["result"])
        if d["status"] == "rejected" and button.button("Reopen", key="reopen" + d["key"]):
            reopen(d["key"])
            st.session_state["message"] = f"Reopened: {d['account_name']} is back in the queue."
            st.rerun()