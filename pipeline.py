#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Created on Sun Dec 13 17:44:09 2026

@author: kristoffoliphant
"""

"""
Daily pipeline: scrape Bellhaven's website, compare it with the CRM,
and save proposed changes for human review. Never writes to the CRM.
"""
import re
import requests
from bs4 import BeautifulSoup
from rapidfuzz import fuzz
from config import SITE_BASE, NAME_MATCH_THRESHOLD, BELLHAVEN_PARENT_ID, CARE_TYPE_MAP
from crm import get_all_accounts
from db import save_proposals


# ===== 1. SCRAPE THE WEBSITE =====

def get_soup(url):
    """Download a page and parse its HTML."""
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def community_links(soup):
    """Return every link on a page that points to a community detail page."""
    links = []
    for a in soup.find_all("a", href=True):
        href = a["href"].replace(SITE_BASE, "")
        if re.fullmatch(r"/communities/[a-z0-9-]+", href):
            links.append(href)
    return links


def find_all_community_urls():
    """Collect community links from the homepage and every directory page.
    The homepage is included because some communities (e.g. Findlay)
    are linked there but missing from the directory."""
    found = community_links(get_soup(SITE_BASE + "/"))
    page = 1
    while True:
        links = community_links(get_soup(f"{SITE_BASE}/communities?page={page}"))
        new = [l for l in links if l not in found]
        if not new:
            break
        found += new
        page += 1
    return list(dict.fromkeys(found))  # drop duplicates, keep order


def value_after(lines, label):
    """Find a 'Label' line and return its value, whether the value is on
    the same line ('Phone: 555...') or on the next line."""
    for i, line in enumerate(lines):
        if line.lower().startswith(label.lower()):
            rest = line[len(label):].strip(" :")
            return rest if rest else (lines[i + 1] if i + 1 < len(lines) else "")
    return ""


def scrape_community(path):
    """Pull name, address, care offerings, and phone from one community page."""
    soup = get_soup(SITE_BASE + path)
    lines = [l.strip() for l in soup.get_text("\n").splitlines() if l.strip()]

    # Address: find the first line containing "City, ST 12345".
    street = city = state = zip_code = ""
    for i, line in enumerate(lines):
        m = re.search(r"([A-Za-z .'-]+),\s*([A-Z]{2})\s+(\d{5})", line)
        if m:
            city, state, zip_code = m.group(1).strip(), m.group(2), m.group(3)
            street = line[:m.start()].strip(" ,")
            if not street:                     # street is on the line above
                street = lines[i - 1]
            break

    phone = re.search(r"\(\d{3}\)\s*\d{3}-\d{4}", soup.get_text())
    return {
        "slug": path.split("/")[-1],
        "name": soup.find("h1").get_text(strip=True),
        "street": street,
        "city": city,
        "state": state,
        "zip": zip_code,
        "care_offerings": value_after(lines, "Care Offerings"),
        "phone": phone.group(0) if phone else "",
        "url": SITE_BASE + path,
    }


def scrape_website():
    return [scrape_community(path) for path in find_all_community_urls()]


# ===== 2. MATCH COMMUNITIES TO CRM ACCOUNTS =====

# Website and CRM write the same address differently ("Lane" vs "Ln").
ABBREVIATIONS = {
    "street": "st", "avenue": "ave", "road": "rd", "drive": "dr",
    "lane": "ln", "boulevard": "blvd", "court": "ct", "place": "pl",
    "parkway": "pkwy", "highway": "hwy",
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northwest": "nw", "northeast": "ne", "southwest": "sw", "southeast": "se", "pike": "pk",
}


def normalize(text):
    """Lowercase, drop punctuation, and abbreviate common address words."""
    words = re.sub(r"[^a-z0-9 ]", " ", str(text).lower()).split()
    return " ".join(ABBREVIATIONS.get(w, w) for w in words)


def is_candidate(account):
    """Only real facilities that haven't already been resolved."""
    return ("(Parent Account)" not in account["name"]
            and not account["duplicate_of_account"]
            and not account["chow_current_account"])


def compare(community, account):
    """Compare one community with one CRM account; return the evidence."""
    same_city = (normalize(community["city"]) == normalize(account["billing_city"])
                 and community["state"] == account["billing_state"])
    same_street = normalize(community["street"]) == normalize(account["billing_street"])
    same_zip = community["zip"] == account["billing_zip"]
    name_score = fuzz.token_set_ratio(normalize(community["name"]),
                                      normalize(account["name"]))
    is_match = (same_street and same_city) or (
        same_city and (same_zip or name_score >= NAME_MATCH_THRESHOLD)
        and name_score >= NAME_MATCH_THRESHOLD)
    return {"is_match": is_match, "same_street": same_street, "same_zip": same_zip,
            "same_city": same_city, "name_score": round(name_score)}


def find_matches(community, accounts):
    """Return every CRM account that matches this community, with evidence."""
    matches = []
    for account in accounts:
        if is_candidate(account):
            evidence = compare(community, account)
            if evidence["is_match"]:
                matches.append((account, evidence))
    return matches

# ===== 3. BUILD PROPOSALS =====

def money(value):
    return float(value or 0)


def needs_chow(account):
    """SOP: revenue history AND outstanding AR means the old account must be preserved."""
    return money(account["lifetime_revenue"]) > 0 and money(account["outstanding_ar"]) > 0


def pick_survivor(community, matches):
    """Choose which account becomes the live Bellhaven record for this building.
    Priority: already under Bellhaven > can be moved directly > has billing history
    > street written exactly like the website > closest name."""
    def rank(match):
        acct, ev = match
        return (acct["parent_id"] == BELLHAVEN_PARENT_ID,
                not needs_chow(acct),
                money(acct["lifetime_revenue"]) > 0,
                acct["billing_street"] == community["street"],
                ev["name_score"])
    return max(matches, key=rank)


def care_type(community):
    """Translate the website's first care offering into the CRM's wording."""
    first = community["care_offerings"].split(",")[0].strip()
    return CARE_TYPE_MAP.get(first, first)


def describe(acct, ev):
    """One-line evidence summary for the reviewer."""
    signals = [s for s in ("same_street", "same_zip", "same_city") if ev[s]]
    return (f"Matched on {', '.join(signals)}; name similarity {ev['name_score']}. "
            f"Current parent: {acct['parent_name'] or 'none'}. "
            f"Revenue ${money(acct['lifetime_revenue']):,.0f}, "
            f"AR ${money(acct['outstanding_ar']):,.0f}.")


def new_account_fields(community, note):
    """Fields for a brand-new account built from the website listing."""
    return {"name": community["name"], "parent_id": BELLHAVEN_PARENT_ID,
            "billing_street": community["street"], "billing_city": community["city"],
            "billing_state": community["state"], "billing_zip": community["zip"],
            "phone": community["phone"], "care_type": care_type(community),
            "status": "Active", "note": note}


def proposals_for_community(community, accounts):
    """Return the list of proposed changes for one website community."""
    site = f"Website: {community['name']}, {community['street']}, {community['city']}, " \
           f"{community['state']} {community['zip']} ({community['url']})"
    matches = find_matches(community, accounts)

    # No CRM account at all -> create one under Bellhaven.
    if not matches:
        return [{"action": "create", "account_id": "", "account_name": community["name"],
                 "community": community["name"],
                 "changes": new_account_fields(community, "Created from Bellhaven website listing."),
                 "evidence": f"{site}. No CRM account found at this address or with a similar name in this city."}]

    proposals = []
    survivor, ev = pick_survivor(community, matches)
    evidence = f"{site}. {describe(survivor, ev)}"

    if survivor["parent_id"] != BELLHAVEN_PARENT_ID and needs_chow(survivor):
        # SOP: leave the old account untouched, create a new one, link old -> new.
        proposals.append({
            "action": "chow", "account_id": survivor["account_id"],
            "account_name": survivor["name"], "community": community["name"],
            "changes": new_account_fields(
                community, f"CHOW: replaces {survivor['account_id']} ({survivor['parent_name']}), "
                           f"which is kept for open AR."),
            "evidence": evidence + " Revenue AND AR > 0, so CHOW instead of re-parenting."})
    else:
        changes = {}
        if survivor["parent_id"] != BELLHAVEN_PARENT_ID:
            changes["parent_id"] = BELLHAVEN_PARENT_ID
        if survivor["name"] != community["name"]:
            changes["name"] = community["name"]
        if normalize(survivor["billing_street"]) != normalize(community["street"]):
            changes["billing_street"] = community["street"]
        if survivor["billing_zip"] != community["zip"]:
            changes["billing_zip"] = community["zip"]
        if survivor["care_type"] != care_type(community):
            changes["care_type"] = care_type(community)
        if changes:
            proposals.append({"action": "update", "account_id": survivor["account_id"],
                              "account_name": survivor["name"], "community": community["name"],
                              "changes": changes, "evidence": evidence})

    # Every other account at the same building points to the survivor.
    for other, other_ev in matches:
        if other is survivor:
            continue
        other_evidence = (f"{site}. {describe(other, other_ev)} Same facility as "
                          f"{survivor['name']} ({survivor['account_id']}).")
        if needs_chow(other):
            proposals.append({"action": "chow_link", "account_id": other["account_id"],
                              "account_name": other["name"], "community": community["name"],
                              "changes": {"chow_current_account": survivor["account_id"]},
                              "evidence": other_evidence + " Has revenue AND AR, so kept as-is and linked."})
        else:
            proposals.append({"action": "duplicate", "account_id": other["account_id"],
                              "account_name": other["name"], "community": community["name"],
                              "changes": {"status": "Inactive",
                                          "duplicate_of_account": survivor["account_id"],
                                          "note": f"Duplicate of {survivor['account_id']} "
                                                  f"({community['name']}, same address)."},
                              "evidence": other_evidence})
    return proposals

def find_orphans(communities, accounts):
    """Accounts under Bellhaven in the CRM that match no community on the website.
    If another operator's account exists at the same address, the facility was sold:
    link to it (CHOW if billing must be preserved, otherwise mark as duplicate).
    Otherwise flag for review, since the new owner is unknown."""
    matched_ids = {acct["account_id"] for c in communities
                   for acct, _ in find_matches(c, accounts)}
    proposals = []
    for acct in accounts:
        if (acct["parent_id"] != BELLHAVEN_PARENT_ID or not is_candidate(acct)
                or acct["account_id"] in matched_ids or acct["status"] == "Needs Review"):
            continue
        location = (f"CRM: {acct['name']}, {acct['billing_street']}, {acct['billing_city']}, "
                    f"{acct['billing_state']} {acct['billing_zip']}. Not listed on Bellhaven's website.")
        new_owner = next((a for a in accounts
                          if is_candidate(a) and a["parent_id"] not in ("", BELLHAVEN_PARENT_ID)
                          and normalize(a["billing_street"]) == normalize(acct["billing_street"])
                          and normalize(a["billing_city"]) == normalize(acct["billing_city"])), None)
        base = {"account_id": acct["account_id"], "account_name": acct["name"], "community": ""}

        if new_owner and needs_chow(acct):
            proposals.append({**base, "action": "chow_link",
                "changes": {"chow_current_account": new_owner["account_id"]},
                "evidence": f"{location} Same address as {new_owner['name']} "
                            f"({new_owner['parent_name']}), so the facility was sold. "
                            f"Revenue AND AR > 0, so this account is kept as-is and linked."})
        elif new_owner:
            proposals.append({**base, "action": "duplicate",
                "changes": {"status": "Inactive", "duplicate_of_account": new_owner["account_id"],
                            "note": f"Facility now operated by {new_owner['parent_name']}; "
                                    f"duplicate of {new_owner['account_id']}."},
                "evidence": f"{location} Same address as {new_owner['name']} "
                            f"({new_owner['parent_name']}). No open AR, so marked duplicate."})
        else:
            proposals.append({**base, "action": "flag",
                "changes": {"status": "Needs Review",
                            "note": "Under Bellhaven in CRM but not listed on Bellhaven's website. "
                                    "Possibly sold or closed; verify current owner."},
                "evidence": f"{location} No other CRM account at this address, so new owner unknown."})
    return proposals


def build_all_proposals(communities, accounts):
    """Every proposal for one pipeline run."""
    proposals = [p for c in communities for p in proposals_for_community(c, accounts)]
    return proposals + find_orphans(communities, accounts)


def run():
    """The daily job: scrape, compare, and queue new proposals for review."""
    communities = scrape_website()
    accounts = get_all_accounts()
    proposals = build_all_proposals(communities, accounts)
    new = save_proposals(proposals)
    print(f"{len(communities)} communities, {len(accounts)} accounts, "
          f"{len(proposals)} proposals found, {new} new added to the review queue.")


if __name__ == "__main__":
    run()