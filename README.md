# Bellhaven CRM ownership sync

Keeps the CRM's facility → parent links in line with what Bellhaven Senior Living publishes on its website.
It scrapes the website, compares it with every CRM account, and queues proposed fixes.
A person reviews each fix in a small web app. Only approved fixes are written to the CRM.

## Setup

Python 3.11+.

```bash
pip install -r requirements.txt
cp .env.example .env        # then put your API token in .env
```

`.env` is git-ignored. The token is only ever read from the environment.

## Run

```bash
python run_pipeline.py          # scrape + match + queue new proposals (never writes to the CRM)
python run_pipeline.py --list   # same, and print every pending proposal
streamlit run app.py            # review: Approve writes to the CRM, Reject just records it
python verify.py                # check the CRM end state after approving
```

## Files

| File | What it does |
|---|---|
| `scraper.py` | Crawls every page of the website (not only the directory) → `data/locations.json` with a source URL per location |
| `crm.py` | Small API client. Token from `CRM_TOKEN` |
| `matcher.py` | Matches locations to accounts, classifies them, applies the CHOW SOP, builds proposals. No API calls |
| `store.py` | SQLite (`data/sync.db`): proposals and decisions. Makes re-runs safe |
| `run_pipeline.py` | The daily job: scrape → match → queue |
| `apply.py` | The only code that writes to the CRM. Runs one approved proposal, with safety checks |
| `app.py` | Streamlit review app |
| `verify.py` | Re-pulls the CRM and checks that approved changes landed and that a re-run proposes nothing |
| `.github/workflows/daily.yml` | Daily schedule |
| `explore.py` | One-off data exploration used at the start |
| `WRITEUP.md` | Approach, decisions, AI use, next steps |

## How it decides

- **Match:** the address is the key (street number + zip, with a street-number + city fallback). Name similarity only supports it. A name alone never makes a match.
- **Proposal types:** `UPDATE` (name/address/care fix), `REPARENT`, `CHOW`, `CHOW_EXISTING`, `DUPLICATE`, `CREATE`, `ORPHAN_REVIEW`.
- **CHOW SOP:** before any parent change, if `lifetime_revenue > 0` and `outstanding_ar > 0`, the old account is left as it is. A new account is created under the right parent (or an existing one is used), and the old account's `chow_current_account` points to it. Otherwise the account is re-parented directly.
- **Safe re-runs:** each proposal has a stable key. Approved or rejected keys are never queued again. Proposals are built from the live CRM, so applied changes don't come back. Accounts already marked as duplicates or CHOW-linked are skipped.

See `WRITEUP.md` for the reasoning behind each choice.
