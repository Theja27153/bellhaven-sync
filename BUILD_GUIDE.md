# Build guide: Bellhaven CRM ownership sync

Deadline: **Dec 18, 2026, 12:13 PM PST**. Budget: about 2 focused hours.
Each step ends with a **checkpoint**: don't move on until it passes.

```
Website ──► scraper.py ──► data/locations.json
                                  │
CRM API ──► crm.py ──────► matcher.py  (match, classify, survivorship, CHOW SOP)
                                  │
                           run_pipeline.py ──► store.py (SQLite: proposals + decisions)
                                  │
                           app.py (Streamlit review) ──► apply.py ──► CRM API
                                  │
                           verify.py (end state + "re-run proposes nothing")
```

---

## Requirements check

Every official requirement, and where the build covers it.

| Requirement | Covered by | Status |
|---|---|---|
| **1. Scraper:** name, address, city, state, zip, care offerings for every location | `scraper.py` crawls all pages (finds Findlay, which only the homepage links), saves `source_url` per location | ✅ Built, 35/35 |
| **2a. Confident match** | Step 7 score ≥ 75 and no field differs → logged, no proposal | Step 7, 9 |
| **2b. Match needing a fix** (wrong parent, outdated name) | `REPARENT`, `CHOW`, `UPDATE` | Step 9 |
| **2c. No CRM account yet** | `CREATE` under Bellhaven | Step 9 |
| **2d. Bellhaven accounts no longer on the website** | `ORPHAN_REVIEW` (Needs Review + note), or `CHOW_EXISTING` / `REPARENT` when a new owner is found | Step 9 |
| **3. Review app** with evidence, approve/reject, approved writes back via the API, nothing writes without approval | `app.py` + `apply.py`; the pipeline itself never writes | Step 15–16 |
| **4. Daily schedule** (cron or GitHub Actions) | `.github/workflows/daily.yml` | Step 19 |
| **4. Safe re-runs:** decided items never re-proposed | Stable key + decisions table + live CRM diff + skip resolved accounts | Step 7, 12–13 |
| **Conventions:** status only Active / Inactive / Needs Review | Only those three values are ever written | Step 9 |
| **Conventions:** duplicate → `duplicate_of_account` = survivor + Inactive | `DUPLICATE` | Step 8–9 |
| **Conventions:** no merge/delete; explain via status + note | Notes on every change; nothing deleted | Step 10 |
| **SOP:** check revenue + AR **before** any parent change | SOP test runs first whenever the parent differs, including no-parent accounts | Step 9 |
| **SOP:** revenue > 0 AND AR > 0 → old account unchanged, new account under correct parent, `chow_current_account` on old | `CHOW`, run as one action, new id saved so retries can't double-create | Step 9, 15 |
| **SOP:** otherwise re-parent directly | `REPARENT` (PATCH `parent_id`) | Step 9 |
| **Writeup** explains duplicate / orphan / status / note choices | `WRITEUP.md` | Step 21 |

### SOP decisions on our actual data

| Account | Moves from → to | Revenue | AR | SOP result |
|---|---|---|---|---|
| Bellhaven of Marietta | Cedar Trail → Bellhaven | 51,250 | 3,800 | **CHOW:** new account, link old |
| Bellhaven of Tiffin | Cedar Trail → Bellhaven | 84,000 | 12,400 | **CHOW:** new account, link old |
| Bellhaven of Sandusky | Bellhaven → Millstone | 130,000 | 5,200 | **CHOW:** link to existing Millstone account (see step 9) |
| Bellhaven Crossings of Lima | Harborview → Bellhaven | 47,000 | 0 | Re-parent (no AR) |
| Bellhaven Meadows of Findlay | none → Bellhaven | 22,000 | 0 | Re-parent (no AR) |
| Cedar Trail of Zanesville | Cedar Trail → Bellhaven | 0 | 0 | Re-parent + rename |
| Kettering Nursing & Rehab (survivor) | none → Bellhaven | 0 | 0 | Re-parent + rename |

Duplicate losers keep their current parent. We mark them, we don't move them, so the SOP isn't triggered. None of them has revenue or AR anyway.

### Gaps found in the first draft, now fixed
1. **A re-run could undo a CHOW.** After a CHOW, the old and new accounts share an address, so the next run would see a "duplicate" and mark the old account Inactive. Fixed: accounts with `chow_current_account` or `duplicate_of_account` set are treated as resolved (step 7).
2. **SOP order.** The parent check and SOP test now run before any other fix, so a CHOW old account never gets a rename or address PATCH (step 9).
3. **New account body.** Defined, and revenue/AR are never copied (step 9).
4. **Sandusky.** The SOP says "create"; we link to the existing Millstone account instead, with the reason recorded (step 9).
5. **Rejected items.** Stated explicitly: they stay rejected unless the evidence changes (step 13).

---

## Phase 1: Foundation (done)

### Step 1. Project setup ✅
- Folder `bellhaven-sync/`, `requirements.txt` (requests, beautifulsoup4, rapidfuzz, python-dotenv, streamlit).
- `.env` holds `CRM_TOKEN` and `CRM_BASE`. `.env` is in `.gitignore`. `.env.example` is committed.
- **Checkpoint:** `python -c "import crm; print(crm.me())"` prints "Token OK".

### Step 2. API client: `crm.py` ✅
- `get_all_accounts()` (paginates), `get_account`, `create_account`, `update_account`.
- **To add:** `get_contacts(account_id)` and `update_contact(contact_id, fields)` for moving contacts off duplicates.

### Step 3. Exploration: `explore.py` ✅
- Pulled 121 accounts, listed parents and counts, scraped the site.
- Output: `data/crm_snapshot.json`, `data/locations.json`.

### Step 4. Scraper: `scraper.py` ✅
- Crawls **every** site page, collects every `/communities/<slug>` link (this catches Findlay, which only the homepage links to), and parses each detail page.
- **Checkpoint:** 35 communities, each with `source_url`.

---

## Phase 2: Find out what the API accepts (10 min)

### Step 5. Test write field names once
The OpenAPI spec doesn't document request bodies, so test before building on them.
1. Pick a harmless account (e.g. one we will touch anyway).
2. `PATCH {"note": "api test"}` → re-GET → confirm it changed → PATCH the note back to its old value.
3. Try a PATCH with a bad status (`"status": "Bogus"`) → expect a 4xx. That tells us the API validates.
4. Do **not** test POST on a real facility yet. Look at the error from `POST {}` to learn the required fields.
5. `GET /contacts?account_id=...` and check the contact fields (`account_id` is the one we'll PATCH).
- **Checkpoint:** you know the accepted field names for PATCH account, POST account and PATCH contact.

---

## Phase 3: Matcher (45 min). The core of the project

### Step 6. `matcher.py`: normalization helpers
- `norm_street(s)`: lowercase, strip punctuation, standard abbreviations:
  `street→st, avenue→ave, road→rd, drive→dr, boulevard→blvd, lane→ln, pike/pk→pike, north→n, south→s, east→e, west→w, northwest→nw ...`
- `street_number(s)`: leading digits (`"1120 W Main St"` → `"1120"`).
- `norm_name(s)`: lowercase, `&→and`, `rehab→rehabilitation`, `health care→healthcare`, `centre→center`, drop "the", punctuation, extra spaces.
- `CARE_MAP = {"Short-Term Rehabilitation & Nursing": "Skilled Nursing", "Assisted Living": "Assisted Living", "Memory Support": "Memory Care"}`.
  Site lists several offerings, CRM holds one. Use the **first** listed offering as the primary type.

### Step 7. Matching: score every (website location, CRM account) pair
Search the **whole** CRM (all parents, plus no parent). Skip parent accounts.

**Skip accounts that are already resolved.** This is what keeps a re-run from undoing or repeating our own work:
- `duplicate_of_account` is set → it's a losing duplicate, already handled.
- `chow_current_account` is set → it's the preserved old account of a CHOW. The facility now lives on the new account.

Without this, after a CHOW is approved the website location would match **both** the old and the new account. The next run would then call them duplicates and propose marking the old account Inactive, which breaks the SOP ("leave the existing account exactly as it is").

| Signal | Points |
|---|---|
| Same street number **and** same zip | +50 (strong key) |
| Same street number + same city/state (zip differs) | +40 (catches Portsmouth's zip typo) |
| Normalized street name similar (rapidfuzz ≥ 85) | +25 |
| Name similarity (rapidfuzz `token_set_ratio`) | +0 to +25 |

Three bands (rule 2):
- **≥ 75: match.** Address agrees.
- **40–74: review band.** Partial evidence. Never auto-linked; shown to the reviewer as "possible match".
- **< 40: no match.**
- Never match on name alone. (This blocks "Amberly Manor" in Colorado, "Maplewood Senior Care Center" and "Union Square Senior Living".)
- Each match keeps a **plain-English reason**, e.g. *"Street number 750 and zip 48162 match; street 'stewart rd' matches; name 62% similar."*

Fallback for a bad CRM address (Ashtabula has a PO Box): same city + state + name similarity ≥ 90 → match, reason says "address in CRM is a PO Box".

**Checkpoint:** print each website location with its matched account IDs. Expect several accounts for Owosso, Monroe, Erie, Port Clinton and Kettering, and none for Batavia, Carlisle, Amberly Manor (Hudson) and Union Square.

### Step 8. Survivorship for duplicates (rule 4)
When one location matches 2 or more accounts, sort them and keep the first:
1. Higher `lifetime_revenue` + `outstanding_ar`
2. More contacts
3. Already under the Bellhaven parent
4. Address matches the website exactly
5. Lowest `account_id` (deterministic tiebreak; the API has no created date)

### Step 9. Classification: what to propose
For each website location, with its survivor:

| Situation | Proposal type | What changes |
|---|---|---|
| No account | `CREATE` | POST new account under Bellhaven with website data |
| Survivor under wrong/no parent, **revenue > 0 AND AR > 0** | `CHOW` | POST new account under Bellhaven → set `chow_current_account` on old. **Nothing else on the old account** |
| Survivor under wrong/no parent, otherwise | `REPARENT` | PATCH `parent_id` (+ name/address/care fixes in the same PATCH) |
| Under Bellhaven, fields differ | `UPDATE` | PATCH only the differing fields: name (rule 1), street/zip, care_type |
| Under Bellhaven, nothing differs | none | logged as "confident match" |
| Each losing duplicate | `DUPLICATE` | `duplicate_of_account`=survivor, `status`=Inactive, note; plus move its contacts |

**SOP order matters.** Check the parent first. If the survivor needs a new parent, apply the SOP test (`lifetime_revenue > 0 AND outstanding_ar > 0`) **before** looking at any other field fix. For a CHOW, the name, address or care fixes go on the **new** account only; the old account gets nothing but `chow_current_account`. The SOP also applies to accounts with **no** parent (Findlay): moving from "none" to Bellhaven is still a parent change.

**Body of a new account (CREATE and CHOW):** name, street, city, state, zip, care_type and phone from the website, `status`=Active, `parent_id`=Bellhaven, and a note. A CHOW note names the old account id. Do **not** copy `lifetime_revenue` or `outstanding_ar`: billing history stays on the old account, which is why it's preserved.

**Fields we compare:** name, street, city, state, zip, care_type, parent. We scrape phone and administrator as evidence only, and don't propose phone changes. The requirement doesn't ask for them, and the site's phone numbers don't look trustworthy: Findlay, OH lists a Michigan area code.

Compare addresses **normalized** (so "Blvd" vs "Boulevard" doesn't create noise), but propose a street fix when normalized streets still differ (e.g. a PO Box).

Then for every CRM account **under the Bellhaven parent** that matched no location:

| Situation | Proposal type | What changes |
|---|---|---|
| Another parent's account sits at the same address | `CHOW_EXISTING` if revenue>0 AND AR>0, else `REPARENT` | Sandusky: `chow_current_account` = the Millstone account id. No new account (it already exists) |
| No other evidence | `ORPHAN_REVIEW` | `status`=Needs Review + dated note (rule 3) |

**Why Sandusky links to the existing Millstone account.** The SOP says "create a new account under the correct parent". Here that account already exists (Millstone Care of Sandusky, same address, no revenue: the typical shape of a CHOW "new" account). Creating another would add a duplicate, which is the very thing we're cleaning up. So we keep the intent of the SOP (old account untouched, `chow_current_account` points to the account under the correct parent) and say so plainly in the writeup. The reviewer sees this reasoning in the app before approving.

### Step 10. Notes
Every change carries a note: **append** to the existing note, never wipe it. Format:
`[2026-12-11 ownership sync] <what> <why>. Source: <website URL>`
Exception: the old account in a CHOW gets **no** note (the SOP says only one field changes).

### Step 11. The proposal object
Each proposal is a dict:
```python
{
  "key": "...",                # stable hash, see step 12
  "type": "REPARENT",
  "account_id": "001LGF...",   # None for CREATE
  "slug": "bellhaven-crossings-of-lima",
  "website": {...},            # scraped record incl. source_url
  "crm_before": {...},         # current CRM record
  "changes": {"parent_id": "0015QA...", "note": "..."},   # exact fields
  "create": {...} or None,     # body for POST (CREATE/CHOW)
  "score": 100, "reason": "...",
  "sop": "No open AR -> re-parent directly",
}
```
Look up the Bellhaven parent ID at runtime (by name). Never hard-code it.

---

## Phase 4: Store + pipeline (15 min)

### Step 12. `store.py`: SQLite, two tables
- `proposals(key PRIMARY KEY, type, account_id, slug, payload_json, created_at)`
- `decisions(key PRIMARY KEY, decision, decided_at, result_json)`. Decision is approved, rejected or failed.
- **Stable key:** `sha1(type | account_id or slug | json.dumps(changes without note, sort_keys=True))`.
  The note has a date in it, so leave it out of the key or every day would make a "new" proposal.

### Step 13. `run_pipeline.py`
1. Scrape → 2. pull CRM → 3. build proposals → 4. insert only keys **not already in `decisions`** → 5. print a summary by type.
- Three layers of safety:
  1. **Decided keys are skipped.** A rejected proposal regenerates the same key every day, so it never comes back.
  2. **Proposals are built from the live CRM.** An applied change produces no diff and no proposal.
  3. **Resolved accounts are skipped** (step 7): CHOW old accounts and duplicates.
- A rejected proposal **does** come back if its evidence changes (e.g. the website changes the address). That's a new key on purpose: new facts deserve a new look.
- **The pipeline never writes to the CRM.** Only `apply.py`, called from the approve button, writes.
- **Checkpoint:** run it twice; the second run adds 0 new proposals. After approving, run it again; still 0.

---

## Phase 5: Sanity check (15 min, together)

### Step 14. Review the queue before approving anything
`python run_pipeline.py --list` prints every proposal: type, facility, changes, score, reason.
Check it against the list we found by hand:
- Renames: Ashland, Grove City, Dayton, Sycamore Ridge, Chagrin Falls, Willow Creek, Chesterton
- Address: Ashtabula (PO Box), Portsmouth (zip). (Toledo/Chesterton streets match once normalized.)
- Re-parent: Lima, Zanesville, Findlay, Kettering survivor
- CHOW: Marietta, Tiffin. CHOW_EXISTING: Sandusky → Millstone
- Duplicates: Owosso 1, Monroe 2, Erie 1, Port Clinton 1, Kettering 2
- Create: Batavia, Carlisle, Amberly Manor (Hudson), Union Square
- Orphan review: Alliance, Coldwater
Anything unexpected: fix the matcher, don't hand-edit the queue.

---

## Phase 6: Review app + apply (30 min)

### Step 15. `apply.py`: the only code that writes
- `apply(proposal)` runs by type. Re-check the CRM first: if the account changed since the proposal was made, stop and mark it failed (no blind overwrites).
- **CHOW as one action:** POST new account → save the new ID in `decisions.result_json` **immediately** → PATCH `chow_current_account` on the old account. If step 2 fails, a retry reuses the saved ID instead of creating a second account.
- **DUPLICATE:** PATCH the loser, then PATCH each of its contacts to the survivor.
- Record the result (new IDs, response) in `decisions`.

### Step 16. `app.py`: Streamlit
- Sidebar: filter by type; counts of pending/approved/rejected.
- Per proposal card:
  - Website data + **source URL link**
  - Current CRM record + **link to the account's CRM browser page** (built from `CRM_BASE` + token from `.env`)
  - Table of **field: before → after**
  - Score, reason, SOP decision
  - **Approve** (calls `apply.py`) and **Reject** buttons
- Only pending proposals show by default. Nothing writes without a click.
- Run: `streamlit run app.py`
- **Checkpoint:** approve one harmless proposal, see it in the CRM browser.

---

## Phase 7: Run it for real (20 min)

### Step 17. Approve the queue
Approve everything that passed step 14. Reject anything you disagree with. Rejecting is a valid decision, and it's recorded.
**This step is what gets graded.**

### Step 18. `verify.py`
- Re-pull the CRM. For each approved decision, check the target fields hold the target values (CHOW: new account exists under Bellhaven, old account's `chow_current_account` points to it, other old fields unchanged).
- Re-run the matcher and assert it produces **0 new undecided proposals**.
- Prints PASS/FAIL per item.

---

## Phase 8: Ship (30 min)

### Step 19. Schedule: `.github/workflows/daily.yml`
Cron `0 11 * * *` (daily), install deps, `python run_pipeline.py` with `CRM_TOKEN` from GitHub Secrets. It only **queues** proposals; approval stays human. Note in the README that it isn't live, and that the SQLite file would need persisting (artifact or a small DB) in production.

### Step 20. README.md
Setup (`pip install -r requirements.txt`, copy `.env.example`), run order (`run_pipeline.py` → `streamlit run app.py` → `verify.py`), file map, schedule.

### Step 21. WRITEUP.md (plain, short sentences)
- Matching approach (address key, three bands, never name-only)
- Decisions: names (rule 1), Union Square (rule 2), orphans (rule 3), duplicates (rule 4), notes, CHOW SOP
- How I used AI tools, and what I checked by hand
- What I'd build next: auto-escalate Needs Review → Inactive after N runs, CMS provider ID matching, hosted DB, email digest of the queue

### Step 22. GitHub
Create a public repo, push. Double-check `.env` is **not** in it: `git ls-files | grep .env` should show only `.env.example`.

### Step 23. Demo video (~2 min)
Open the app → show 2–3 proposals with evidence (one CHOW) → approve one → reject one → open the CRM browser and show the change.

### Step 24. Submit
Repo link, video link (anyone with link can view), honest time spent, writeup.

---

## Time plan

| Phase | Time |
|---|---|
| 1 Foundation | done |
| 2 API test | 10 min |
| 3 Matcher | 45 min |
| 4 Store + pipeline | 15 min |
| 5 Sanity check | 15 min |
| 6 App + apply | 30 min |
| 7 Approve + verify | 20 min |
| 8 Ship | 30 min |
