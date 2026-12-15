# Bellhaven CRM Sync

Keeps Bellhaven Senior Living's facilities accurate in the CRM. A daily pipeline scrapes Bellhaven's website, compares every community with the CRM, and queues proposed changes. A reviewer approves or rejects each one in a small local app. Only approved changes are written to the CRM.

## How to run

```
pip install -r requirements.txt
echo 'CRM_TOKEN=your_token' > .env
python pipeline.py        # scrape, match, queue new proposals (never writes to the CRM)
streamlit run app.py      # review queue: Approve writes to the CRM, Reject only records
```

## Files

| File | Job |
|---|---|
| `config.py` | Settings: URLs, token (from `.env`), Bellhaven parent ID, match threshold, care-type mapping |
| `crm.py` | Every CRM API call: read all accounts (paginated), PATCH, POST |
| `pipeline.py` | The daily job: 1) scrape, 2) match, 3) build proposals, then save them |
| `db.py` | SQLite review queue: proposals and decisions |
| `app.py` | Streamlit review app |
| `.github/workflows/daily.yml` | Daily schedule |

## Approach

**Scraping.** The pipeline reads the homepage plus every directory page, then opens each community's page for street, zip, phone and care offerings. The homepage is included on purpose: it links to Bellhaven Meadows of Findlay, which is missing from the directory (the homepage says 35 communities, the directory lists 34).

**Matching.** Addresses are normalized first (lowercase, no punctuation, "Street"→"St", "Pike"→"Pk", etc.). A CRM account matches a community if:
- street and city/state match (this catches renamed facilities like Riverbend Manor → Bellhaven of Chagrin Falls, and zip typos like Portsmouth), or
- city/state match and the name similarity is at least 85 (this catches PO-box addresses like Ashtabula).

Names alone are not trusted: "Amberly Care Center" (Grand Rapids, MI) is not Amberly Manor (Hudson, OH), and "Union Square Senior Living" (240 Market St) is a different building from Bellhaven at Union Square (118 Union Square Dr). Parent accounts and accounts already resolved (`duplicate_of_account` or `chow_current_account` set) are never candidates.

**Proposals.** For each community:
- **No matching account** → create one under Bellhaven (Batavia, Carlisle, Union Square, Amberly Manor).
- **One account** → update whatever differs from the website: parent, name, street, zip, care type.
- **Several accounts at the same building** (leftover records from previous owners) → pick one survivor; every other one becomes a duplicate (Inactive + `duplicate_of_account`), or gets a CHOW link if it still has open AR.

Survivor priority: already under Bellhaven → can be moved without CHOW → has billing history → street written exactly like the website → closest name. Every old record stays in the CRM; the losing copies point to the survivor, so the history is kept.

For CRM accounts under Bellhaven that are not on the website:
- **Another operator's account exists at the same address** → the facility was sold. Bellhaven of Sandusky shares an address with Millstone Care of Sandusky and has revenue and AR, so it keeps everything and gets `chow_current_account` pointing to Millstone's account.
- **No other account there** → `Needs Review` plus a note (Alliance, Coldwater). We can't tell from Bellhaven's website whether they were sold or closed, so I flag them rather than inactivating.

## CHOW SOP

Implemented in `needs_chow()`: revenue > 0 **and** AR > 0.
- **Both true** (Tiffin, Marietta) → the old account is left exactly as it is. A new account is created under Bellhaven with a note naming the account it replaces, and only `chow_current_account` is set on the old account. One approval runs both calls in order: create, then link.
- **Otherwise** (Lima: revenue but AR = 0; Findlay; Zanesville; Kettering) → re-parent directly.

## Safe re-runs

Each proposal has a key built from its action, account and exact changes. The database stores keys with `INSERT OR IGNORE`, so a second run adds nothing that is already pending, approved or rejected (verified: first run 29 new, second run 0 new). Approved changes also stop being proposed, because the CRM now matches the website. Proposal text contains no dates, so the same finding produces the same key every day. Accounts with `chow_current_account` or `duplicate_of_account` set are skipped.

## Review app

Each card shows Current → Proposed for every field (IDs shown with names) and the evidence. Approve writes through the API and records the result. If a write fails, the proposal stays pending and the error is shown. Reject writes nothing. Rejected items can be **reopened**, so a reviewer can recover from a mistaken rejection; only rejections can be reopened, since they never touched the CRM.

## Decisions worth noting

- **Phone numbers are not used for matching or updates.** The website's area codes don't fit the facility states, so they look unreliable. New accounts copy the website's phone.
- **Care types** are mapped from website wording to CRM wording (Short-Term Rehabilitation & Nursing → Skilled Nursing, Memory Support → Memory Care). No existing account needed a change.
- **Demo rejection:** in the video I rejected the Coldwater flag to show the reject path, then reopened and approved it afterward, because I believe the flag is correct.

## Result

29 proposals were reviewed and approved: 13 updates (re-parents, renames, address and zip fixes), 2 CHOWs, 1 CHOW link (Sandusky), 7 duplicates, 4 new accounts and 2 review flags. After approval, a fresh pipeline run proposes nothing new.
