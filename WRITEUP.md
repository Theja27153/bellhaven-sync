# Writeup

## Result

The Bellhaven website lists 35 communities. When I started, 16 matched the CRM. The other 19, plus 10 accounts that needed cleanup, gave 29 proposals. I reviewed each one in the app and approved them. A fresh run now reports 35 of 35 correct and 0 new proposals.

## Matching approach

I match on the building, not the name. Names change after an acquisition. Addresses don't.

- I normalize addresses first: case, punctuation, and short forms like Road/Rd, Avenue/Ave, North/N.
- A CRM account is the same facility when the street matches **and** either the town or the ZIP matches. Allowing town or ZIP caught Portsmouth, where the CRM ZIP had two digits swapped.
- A name alone never makes a match. The CRM has an "Amberly Manor" in Colorado. The website's Amberly Manor is in Hudson, OH. Same name, different building, so it got a new account.
- One exception: if the CRM has no street at all (Ashtabula had a PO box), I accept the same town plus the same name.
- I search the whole CRM, not just the Bellhaven parent. Most of the work was in accounts still under Harborview, Cedar Trail or no parent, which the About page explains.
- The scraper reads the directory and the home page. Findlay is only linked from the home page. If it finds fewer communities than the directory says, the run stops instead of guessing.

Each proposal in the app shows the website data with its link, the current CRM record, the exact fields that would change, and plain reasons for the match.

## Decisions

**Duplicates.** When a building has more than one account, I keep one and mark the rest. The keeper is chosen in a fixed order: already under Bellhaven, no open billing, active, has revenue, phone matches the site, administrator matches, name matches, more contacts, parent named on the About page, street written exactly like the site. The full order is `_rank` in `crm_sync/matcher.py`, and the app says which rule decided it. The other copies get `duplicate_of_account` set to the keeper, status Inactive, and a note. They keep their parent, so the SOP doesn't apply. I don't move contacts, but the app warns when a duplicate still has some.

**Kettering** was the hardest call. Three accounts, none under Bellhaven, no revenue or contacts to tell them apart. I kept the Harborview one, because Harborview is named as acquired and its street matches the site exactly ("Pike", not "Pk"). That's a weak tie-breaker, and it's the call I'm least sure about.

**Orphans** (under Bellhaven, not on the website). Alliance and Coldwater dropped off the site, but nothing shows who owns them now. Dropping off a website isn't proof of a closure, so I set them to Needs Review with a note and left the parent alone.

**Sandusky** dropped off the site too, but Millstone already has an active account at the same address. That's a change of ownership. Sandusky has revenue and open AR, so under the SOP I left it as it is and set `chow_current_account` to Millstone's account. The SOP says to create a new account. Here one already existed, and creating another would have made a duplicate. This is the one place I read the SOP by its intent, not its wording.

**Status.** I only used the three allowed values. Inactive is only for duplicates, where the evidence is strong. Needs Review is for anything I couldn't confirm.

**Notes.** Every change adds a dated line saying what changed, why, and where the evidence came from. I add to the existing note and never overwrite it. The old account in a CHOW gets no note, because the SOP says to leave it exactly as it is. The explanation goes on the new account.

**Names and phones.** I use the exact name from the website. For a real rename, the old name goes in the note. I show phone differences but don't change them, since the CRM number could be a direct line.

## Billing SOP

Before any parent change, the app checks `lifetime_revenue > 0 AND outstanding_ar > 0`.

- Marietta and Tiffin had both, under Cedar Trail. For each, the app creates a new account under Bellhaven, then sets `chow_current_account` on the old one. Nothing else on the old account changes.
- Lima and Findlay had revenue but no AR, so they were re-parented directly. Zanesville and Kettering had neither.
- The check runs twice: when the proposal is made and again right before writing, in case AR changed in between.
- A CHOW runs as one action. If it stops after creating the new account, approving again continues from there and doesn't create a second one.

## Safe re-runs

- Each proposal has a key built from the accounts and the new values. The note and other incidental fields are left out, so the same fix gets the same key every day. Approved or rejected keys are never proposed again.
- A rejected change can't sneak back inside a different proposal either. The app remembers rejected field values per account.
- Before writing, the app checks that the CRM record hasn't changed since the proposal was made. If it has, it writes nothing and asks for a new run. After writing, it reads the record back to confirm the change was stored.
- A pending proposal that's no longer needed (for example, someone fixed it by hand) is closed on the next run.
- The daily job is a cron entry in `schedule/crontab.example`. I chose cron over GitHub Actions because the decisions live in a local SQLite file, and an Actions runner would lose it after every run. The job only reads and queues. Approving stays with a person.

## How I used AI tools

I used Claude Code throughout, as a pair programmer. I directed it and checked what it produced.

- **Exploration first.** I had it pull every CRM account and scrape the site, then we listed the traps by hand before writing any matching code: the hidden Findlay link, the acquisitions on the About page, duplicates, the PO box, the swapped ZIP, and same-name facilities in other states.
- **Judgment calls were mine.** Before building, I decided the rules for names, near-matches like Union Square, orphans, the duplicate keeper, and the Sandusky case. I asked it to explain the standard CRM practice for each, then picked.
- **Checking its work.** I compared the proposals against our hand-made list of traps. I had it test the API's write fields on one account and restore it, because the spec doesn't document request bodies. I also had it test the write logic against a fake CRM before anything touched the real one.
- **It caught real problems.** One example: a re-run could have seen a CHOW's old and new accounts as duplicates and marked the old one Inactive, which breaks the SOP. The fix was to treat already linked accounts as resolved.
- **Final version.** My first prototype was a simple Streamlit app. For the final version I rebuilt it to be sturdier, with the same rules: a small FastAPI review app, a test suite that runs against a fake CRM server, a second SOP check right before every write, and a read-back after each write to confirm the CRM actually stored it.

## What I'd build next

- Escalate Needs Review to Inactive automatically after a facility stays off the website for several runs.
- Match on a hard identifier like the CMS provider number, not only addresses.
- Move the decisions database somewhere shared, so the schedule can run in the cloud and several reviewers see one queue.
- Send a short daily digest of new proposals by email or Slack.
- Bulk approve for low-risk types like renames, once a reviewer trusts them.

## Time spent

_[Fill in honestly before submitting.]_
