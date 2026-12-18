# Bellhaven CRM Ownership Sync

[![CI](https://github.com/Theja27153/bellhaven-sync/actions/workflows/ci.yml/badge.svg)](https://github.com/Theja27153/bellhaven-sync/actions/workflows/ci.yml)

Scrapes the Bellhaven website, compares it with the CRM and creates proposals. I review them in a small local app, and only approved changes are written to the CRM.

The full writeup (approach, decisions, AI use, next steps) is in [WRITEUP.md](WRITEUP.md).

## Architecture

```text
Operator website → scraper → normalized locations
                                  ↓
CRM read API → account/contact matcher → change proposals
                                              ↓
                                     local SQLite ledger
                                              ↓
                                  FastAPI review interface
                                              ↓
                                 approved changes → CRM API
```

The pipeline reads source data and records proposals locally. The review flow validates account state before applying approved writes, stores decisions, and resumes interrupted ownership transfers.

## Evaluate locally (no CRM credentials required)

The fixture-backed test suite exercises website scraping, address and ownership matching, approval/rejection, and CRM write safeguards against an in-process fake API. Install [uv](https://docs.astral.sh/uv/) and run:

```sh
uv sync --locked
uv run --locked pytest
```

These tests do not connect to the live CRM.

## Live integration setup

You need [uv](https://docs.astral.sh/uv/).

```sh
cp .env.example .env      # add your CRM token
uv run crm-sync run       # scrape, match and save proposals (read only)
uv run crm-sync review    # review app on http://127.0.0.1:8010
```

The daily cron entry is in `schedule/crontab.example`. I used cron because decisions are saved in a local SQLite file, and a GitHub Actions runner would lose that file after every run.

## Results

The site has 35 communities. 16 already matched the CRM. The rest gave 29 proposals:

| Type | Count | Facilities |
|---|---|---|
| Change parent | 4 | Lima, Findlay, Zanesville, Kettering |
| CHOW, new account | 2 | Marietta, Tiffin |
| CHOW, link only | 1 | Sandusky |
| New account | 4 | Amberly Manor, Union Square, Batavia, Carlisle |
| Duplicate | 7 | Monroe (2), Kettering (2), Owosso, Port Clinton, Erie |
| Wrong or old name | 7 | Chagrin Falls, Chesterton, Willow Creek, Ashland, Grove City, Dayton, Sycamore Ridge |
| Wrong address | 2 | Ashtabula (PO box), Portsmouth (ZIP) |
| Needs Review | 2 | Coldwater, Alliance |

## Matching

I match on street address plus city or ZIP, after normalizing things like "Road" and "Rd". Names are not reliable here. There is an Amberly Manor in Colorado that has nothing to do with the one in Hudson, OH. Name and city are only used when the CRM has no street, like the PO box for Ashtabula.

If a building has more than one account, I keep the one already under Bellhaven. If that doesn't settle it, I look at status, revenue, phone and administrator. The full order is in `_rank` in `crm_sync/matcher.py`, and the app shows the reason.

Findlay is only linked from the home page, not from the directory, so the scraper checks both.

## Billing SOP

If an account has revenue and open AR, its parent is not changed. A new account is created and `chow_current_account` is set on the old one. Nothing else on the old account is touched. Otherwise the parent is changed directly. This is checked when the proposal is made and again right before writing.

- Marietta and Tiffin have open AR under Cedar Trail, so both get a new account.
- Sandusky is no longer on the Bellhaven site, and Millstone already has an account at the same address. It has open AR, so I only link the old account to Millstone's.

## Decisions I had to make

- **Kettering:** there are three accounts, none under Bellhaven, with no revenue or contacts to tell them apart. One has no parent. The other two are under Harborview and Cedar Trail, and the About page says communities from both joined Bellhaven. I kept the Harborview one because its street is also written exactly as on the website ("Pike", while the Cedar Trail one has "Pk"). That is a weak tie-breaker, so this is the one I am least sure about.
- **Coldwater and Alliance:** they are not on the site, but nothing shows who owns them now. I set them to Needs Review with a note and left the parent as it is.
- **Names:** I use the exact name from the website. If it was a real rename, the old name goes in the note.
- **Phones and contacts:** phone differences are shown but not changed, since the CRM number could be a direct line. Contacts on duplicate accounts are not moved.

## Re-runs

Each proposal has a key made from the account and the new values, so the same proposal gets the same key every day. Once it is approved or rejected, it is not proposed again.

If the CRM record changed after the proposal was made, the app refuses to write and asks for a new run. If a CHOW stops halfway, approving it again continues from there and does not create a second account.

If the scraper finds fewer communities than the directory says it has, the run stops.
