# Writeup: Bellhaven CRM ownership sync

## What it does

The pipeline reads the Bellhaven website and the whole CRM. It compares them and turns every difference into a proposal with evidence. A reviewer approves or rejects each one in a small Streamlit app. Only approved proposals are written to the CRM. A daily job can run the comparison, but it never writes.

## Matching approach

The address is the key. A facility can be renamed. Its building doesn't move.

- I normalize addresses first: lowercase, no punctuation, and standard short forms (Street → St, Boulevard → Blvd, Northwest → NW, Pk → Pike).
- Street number + zip is the strong signal (50 points). Street number + city is a fallback (40 points). That fallback caught Portsmouth, where the CRM zip had two digits swapped.
- A similar street name adds 25 points. Name similarity (rapidfuzz) adds up to 25.
- 75 or more is a match. A name alone can never reach 75. That rule is what kept "Amberly Manor" in Hudson, OH from matching "Amberly Manor" in Colorado.
- One fallback: if the CRM has no street address at all (Ashtabula had a PO Box), a near-exact name in the same city counts as a match.
- I search the whole CRM, not just the Bellhaven parent. Most of the interesting cases were sitting under Harborview, Cedar Trail, or no parent.

Every proposal carries its score and a plain-English reason, like "street number 750 and zip 48162 match; name 70% similar".

## Decisions and why

**Names.** The operator's own website is the source of truth for names. So I proposed renames even when the difference was small ("Rehab and" vs "Rehabilitation &"). The old name stays in the note. A reviewer can reject any rename they think is noise.

**Union Square.** The website lists 118 Union Square Dr, New Albany. The CRM has "Union Square Senior Living" at 240 Market St, New Albany, under Juniper. Same town, similar name, different street. I treated it as a different facility and proposed a new account. Linking on a name would risk moving a competitor's facility. The About page names Harborview and Cedar Trail as acquisitions, not Juniper. The new account's note points to the Juniper account so a person can check.

**Orphans** (under Bellhaven, not on the website). Missing from one website is weak evidence. It could be a site change. So Alliance and Coldwater go to Needs Review with a dated note, not Inactive. A good next step would be to escalate to Inactive after the facility is missing for several runs in a row.

**Sandusky.** It's not on the website, and a Millstone account sits at the exact same address. That looks like a sale. Sandusky has revenue and open AR, so the SOP applies: the old account stays as it is. The SOP says to create a new account under the new parent. Here that account already exists. Creating another would add a duplicate. So I set `chow_current_account` to the existing Millstone account instead. This is the one place I didn't follow the SOP word for word, and I want to be upfront about it.

**Duplicates.** Five facilities had two or three accounts (Owosso, Monroe, Erie, Port Clinton, Kettering). The survivor is the copy that would cost the most to lose, in this order: revenue + AR, number of contacts, already under Bellhaven, address matches the website exactly, lowest id. The losers get `duplicate_of_account`, status Inactive, and a note. They keep their old parent. Marking isn't moving, so the SOP doesn't apply. None of them had revenue or AR anyway. The losing Owosso copy had one contact, which I moved to the survivor so it doesn't sit on an inactive account.

**Status.** I only used the three allowed values. Active for everything current. Inactive only for duplicates, where the evidence is strong. Needs Review where I wasn't sure.

**Notes.** Every change adds a dated line to the note, saying what changed, why, and the website URL. I append and never overwrite. The one exception is the old account in a CHOW: the SOP says to leave it exactly as it is, so it gets no note. The reason lives on the new account's note instead.

## The CHOW SOP

Before any parent change, the code checks `lifetime_revenue > 0 AND outstanding_ar > 0`.

- Both above zero (Marietta, Tiffin): create a new account under Bellhaven with the website data, then set `chow_current_account` on the old account. Nothing else on the old account changes. Revenue and AR are not copied to the new account.
- Otherwise (Lima and Findlay had revenue but no AR; Zanesville and Kettering had neither): re-parent directly.
- Findlay had no parent at all. Going from no parent to Bellhaven is still a parent change, so the SOP check still runs.

The CHOW runs as one action. The new account's id is saved right after it's created. If linking the old account fails, a retry reuses that id instead of creating a second account. The apply step also re-reads the account before writing. If revenue or AR changed since the proposal was made, it stops.

## Safe re-runs

Three layers:
1. Each proposal has a stable key: a hash of its type, its target and the target values. The note is left out because it has the date in it. Approved or rejected keys are never queued again.
2. Proposals are built from the live CRM, so a change that's already applied produces no difference.
3. Accounts already marked as duplicates, or already CHOW-linked, are skipped. Without this, the old and new CHOW accounts would look like duplicates the next day.

A rejected proposal comes back only if its evidence changes, for example if the website changes the address. That's on purpose.

## How I used AI tools

I used Claude Code as a pair programmer. It wrote most of the code. I directed it and checked the results. What that looked like in practice:

- We explored the data first and listed the traps by hand before writing any matching code. I then compared the matcher's output against that hand-made list.
- I had it test the API's write fields on one account (and put it back) before building on them, because the spec doesn't document request bodies.
- I made the judgment calls: the four ambiguous cases above and the Sandusky deviation.
- It tested the apply step against a fake in-memory CRM before anything touched the real one. That test approved all 29 proposals on the fake copy and checked that a re-run then proposed nothing.
- It caught one bug in its own first design: a re-run could have marked a CHOW's old account as a duplicate. The fix was the "skip resolved accounts" rule.

## What I'd build next

- Escalate Needs Review to Inactive after N daily runs without the facility on the website.
- Match on a hard identifier, such as the CMS provider number, instead of only addresses.
- Keep the decisions database somewhere shared, so the daily job and the reviewers see the same queue.
- A daily email or Slack digest of new proposals.
- Allow bulk approve for the low-risk types (renames) once the reviewer trusts them.

## Time spent

_To fill in honestly before submitting._
