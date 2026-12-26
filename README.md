# Bellhaven CRM Ownership Sync

[![CI](https://github.com/Theja27153/bellhaven-sync/actions/workflows/ci.yml/badge.svg)](https://github.com/Theja27153/bellhaven-sync/actions/workflows/ci.yml)

Scrapes the Bellhaven website, compares it with the CRM and creates proposals. I review them in a small local app, and only approved changes are written to the CRM.

The full writeup (approach, decisions, AI use, next steps) is in [WRITEUP.md](WRITEUP.md).

## Explore the public demo

[Interactive synthetic demo](https://bellhaven-sync.amplify.app/) illustrates the workflow without connecting to any CRM or loading the assessment fixtures. It contains fictional facilities, account identifiers, addresses, revenue and billing balances. The Python reconciler generates the snapshot used by the static browser interface.

- Review direct ownership changes, billing-held ownership changes, missing accounts, duplicates and unlisted facilities.
- Compare source and CRM fields, reasons, proposed changes and billing policy.
- Approve or reject proposals, move decisions back to review and reset the demo. Decisions remain in the browser; no account is created or updated outside the simulation.

To run locally:

```sh
uv sync --locked
uv run --locked python -m crm_sync.demo
uv run --locked python -m http.server 8011 --bind 127.0.0.1 --directory demo
```

Open http://127.0.0.1:8011. The generated `demo/data.json` is committed for static hosting and checked against the matcher output in CI. Amplify serves the current demo, and the previous GitHub Pages deployment remains available as a snapshot. For any static host, set the output directory to `demo` and use relative asset paths. Do not deploy the FastAPI integration to a public host.

### Deploy the static demo on AWS Amplify Gen 3

Pushes to `main` automatically deploy the static demo to production on the Amplify Basic plan. `amplify.jsonc` publishes only `demo/`. If the synthetic fixture changes, regenerate and verify it with the commands above before committing it. To validate the static files in an Amplify preview, run `aws amplifygen3 deploy --env preview --prebuilt demo` from the repository root.

The static demo requires no AWS backend, external integration, real CRM credentials, or paid service. Keep the actual Python integration local.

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

The pipeline reads source data and records proposals locally. The review flow validates account state before applying approved writes, stores decisions, and resumes interrupted ownership transfers. The matcher emits a stable identity, a typed sequence of intended writes, guarded original fields, a side-by-side comparison, and evidence; the browser demo renders these same proposal objects without running the executor.

| Module | Responsibility |
|---|---|
| `scraper.py`, `normalize.py` | Read the directory and detail pages; normalize addresses, names and care types |
| `crm.py` | Read paginated accounts/contacts and issue explicit, authorized writes |
| `matcher.py`, `proposals.py` | Resolve facility matches, ownership, billing holds and explainable changes |
| `store.py`, `pipeline.py` | Persist the proposal queue, decisions, write checkpoints and run summaries |
| `executor.py`, `web/` | Validate dependencies and guarded fields, apply a claimed approval, and verify stored fields |
| `demo.py`, `demo/` | Generate synthetic proposals and render a separate browser-only demo |

## Reliability and deployment boundaries

The CLI is a local integration prototype. Keep it on the loopback interface, use one review server and one scheduled run at a time, protect `.env` and the SQLite database, and back up the database. The review server restricts HTTP Host to loopback names to reduce DNS-rebinding risk. State-changing requests reject foreign Origin and cross-site Fetch Metadata headers and require a random, per-process form token; a stale browser page must be reloaded after server restart. The reviewer has no authentication or per-user audit identity. A shared deployment requires operator access control, authenticated approvals, session-bound CSRF protection, managed secrets, redacted logs and durable storage.

CRM pagination now rejects repeated IDs, inconsistent totals and truncated pages so missing records cannot become proposals silently. A queue refresh locks its SQLite write transaction before reading statuses, and approval reads the payload after claiming it. Known partial writes remain pending across refreshes and cannot be rejected as if nothing happened. A failed run records its error, including failures when synchronizing the queue. A partially successful remote write whose response and local checkpoint are both lost still requires manual reconciliation; the CRM lacks conditional writes and transaction support, and a separate customer-system change can race preflight validation. Cross-proposal conflicts and multi-process scheduling require stronger coordination before production.

Matcher scans are proportional to the number of website locations times the number of open CRM accounts, plus comparisons for unlisted facilities; scraping and account writes are sequential. At the existing assessment size this is straightforward to inspect. For larger workloads, measure source latency, consider indexed normalized address keys and bounded concurrent detail reads, and use a CRM snapshot or cursor pagination. These performance changes require source-specific load and rate-limit testing. The public static demo has no network dependency beyond fetching its own generated data.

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

If the CRM record changed after the proposal was made, the app refuses to write and asks for a new run. If a CHOW stops halfway after the new account ID was checkpointed locally, retrying resumes from that checkpoint. If the create request may have succeeded but no account ID was saved, reconcile the CRM against the local ledger before retrying. Check whether the new account already exists and whether the old account links to it. Resolve any uncertain write outcome before approving again.

If the scraper finds fewer communities than the directory says it has, the run stops.
