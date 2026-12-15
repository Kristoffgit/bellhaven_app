#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Sun Dec 13 14:09:17 2026

@author: kristoffoliphant
"""

"""
Central configuration: API and website URLs, credentials,
and the settings used by the pipeline and review app.
"""
import os
from dotenv import load_dotenv

load_dotenv()  # loads CRM_TOKEN from the .env file

#CRM API
API_BASE = "https://analyst-assessment-production.up.railway.app/api/v1"
CRM_TOKEN = os.getenv("CRM_TOKEN")
HEADERS = {"Authorization": f"Bearer {CRM_TOKEN}"}

#Website
SITE_BASE = "https://analyst-assessment-production.up.railway.app"

# --- Bellhaven ---
BELLHAVEN_PARENT_ID = "0015QAPLGS3FVYEEEM"

# --- Matching between CRM and webpage ---
NAME_MATCH_THRESHOLD = 85   # 0-100 fuzzy name similarity

# --- Care types: website wording -> CRM wording ---
CARE_TYPE_MAP = {
    "Short-Term Rehabilitation & Nursing": "Skilled Nursing",
    "Assisted Living": "Assisted Living",
    "Memory Support": "Memory Care",
}

# --- Review database ---
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "proposals.db")