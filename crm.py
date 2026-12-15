#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Sun Dec 13 16:31:35 2026

@author: kristoffoliphant
"""

"""
CRM API client: every read and write to the CRM goes through this file.
"""
import requests
from config import API_BASE, HEADERS


def _rows(data):
    """Return the list of records, whether the API sends a bare list
    or wraps it in a dict like {"items": [...]}."""
    if isinstance(data, list):
        return data
    for key in ("items", "data", "results", "accounts"):
        if key in data:
            return data[key]
    raise ValueError(f"Unexpected response format: {list(data)}")


def get_all_accounts():
    """Fetch every account, following pagination until no rows remain."""
    accounts, page = [], 1
    while True:
        r = requests.get(f"{API_BASE}/accounts", headers=HEADERS,
                         params={"page": page, "page_size": 50}, timeout=30)
        r.raise_for_status()
        rows = _rows(r.json())
        accounts.extend(rows)
        if len(rows) < 50:
            return accounts
        page += 1


def get_account(account_id):
    r = requests.get(f"{API_BASE}/accounts/{account_id}", headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json()


def update_account(account_id, changes):
    """PATCH only the given fields, e.g. {"parent_id": "123"}."""
    r = requests.patch(f"{API_BASE}/accounts/{account_id}", headers=HEADERS,
                       json=changes, timeout=30)
    r.raise_for_status()
    return r.json()


def create_account(fields):
    """POST a new account; returns the created record (including its new id)."""
    r = requests.post(f"{API_BASE}/accounts", headers=HEADERS, json=fields, timeout=30)
    r.raise_for_status()
    return r.json()


if __name__ == "__main__":
    # Quick read-only check of the CRM contents.
    import json
    accounts = get_all_accounts()
    print(f"{len(accounts)} accounts pulled\n")
    print("Fields on an account:", list(accounts[0].keys()), "\n")
    print("Example account:\n", json.dumps(accounts[0], indent=2))
    

