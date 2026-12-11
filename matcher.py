"""Match website locations to CRM accounts and turn the differences into proposals.

Nothing in this file writes to the CRM. It only builds a list of proposals.

Rules (see WRITEUP.md for the why):
  1. The website is the source of truth for names and addresses.
  2. A match needs the address to agree. A name alone is never enough.
  3. A Bellhaven account missing from the website goes to Needs Review, not Inactive,
     unless we find who owns it now.
  4. Duplicates: keep the account that is most expensive to lose.
  SOP: before any parent change, if lifetime_revenue > 0 AND outstanding_ar > 0,
       leave the old account alone and link it to an account under the new parent (CHOW).
"""
import hashlib
import json
import re
from datetime import date

from rapidfuzz import fuzz

TODAY = date.today().isoformat()
BELLHAVEN_PARENT_NAME = "Bellhaven Senior Living (Parent Account)"
MATCH_SCORE = 75     # at or above: same facility
REVIEW_SCORE = 40    # between this and MATCH_SCORE: "possible match", shown to the reviewer only

CARE_MAP = {
    "Short-Term Rehabilitation & Nursing": "Skilled Nursing",
    "Assisted Living": "Assisted Living",
    "Memory Support": "Memory Care",
}

STREET_WORDS = {
    "street": "st", "avenue": "ave", "road": "rd", "drive": "dr", "boulevard": "blvd",
    "lane": "ln", "pk": "pike", "court": "ct", "place": "pl", "parkway": "pkwy",
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northwest": "nw", "northeast": "ne", "southwest": "sw", "southeast": "se",
}


# ---------- normalization ----------

def clean(text):
    """Lowercase, '&' -> 'and', drop punctuation, squash spaces."""
    text = (text or "").lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    return " ".join(text.split())


def norm_street(street):
    return " ".join(STREET_WORDS.get(w, w) for w in clean(street).split())


def street_number(street):
    m = re.match(r"\s*(\d+)", street or "")
    return m.group(1) if m else ""


def norm_name(name):
    text = clean(name)
    text = text.replace("health care", "healthcare").replace("centre", "center")
    text = re.sub(r"\brehab\b", "rehabilitation", text)
    return " ".join(w for w in text.split() if w != "the")


# ---------- matching ----------

def score_pair(loc, acct):
    """Return (score 0-100, plain-English reason) for one website location vs one CRM account."""
    num = street_number(loc["street"])
    same_num = num != "" and num == street_number(acct["billing_street"])
    same_zip = loc["zip"] == acct["billing_zip"]
    same_city = clean(loc["city"]) == clean(acct["billing_city"]) and loc["state"] == acct["billing_state"]
    street_sim = fuzz.ratio(norm_street(loc["street"]), norm_street(acct["billing_street"]))
    name_sim = fuzz.token_set_ratio(norm_name(loc["name"]), norm_name(acct["name"]))

    score, reasons = 0, []
    if same_num and same_zip:
        score += 50
        reasons.append(f"street number {num} and zip {loc['zip']} match")
    elif same_num and same_city:
        score += 40
        reasons.append(f"street number {num} and city match, but zip differs "
                       f"({acct['billing_zip']} in CRM vs {loc['zip']} on site)")
    if street_sim >= 85:
        score += 25
        reasons.append(f"street name matches ({street_sim:.0f}%)")
    score += round(name_sim * 0.25)
    reasons.append(f"name {name_sim:.0f}% similar")

    # Fallback: the CRM has no street address at all (e.g. a PO Box). Then name + city must be near-exact.
    if score < MATCH_SCORE and not street_number(acct["billing_street"]) and same_city and name_sim >= 90:
        score = MATCH_SCORE
        reasons = [f"CRM address is '{acct['billing_street']}' (not a street address); "
                   f"same city and name {name_sim:.0f}% similar"]

    return min(score, 100), "; ".join(reasons)


def is_resolved(acct):
    """Already handled by an earlier run: a losing duplicate, or the preserved old side of a CHOW."""
    return bool(acct["duplicate_of_account"] or acct["chow_current_account"])


def candidate_accounts(accounts):
    """Facility accounts we are allowed to match against: not parents, not already resolved."""
    parent_ids = {a["parent_id"] for a in accounts if a["parent_id"]}
    return [a for a in accounts
            if a["account_id"] not in parent_ids
            and "(Parent Account)" not in a["name"]
            and not is_resolved(a)]


def has_billing(acct):
    """The SOP test."""
    return acct["lifetime_revenue"] > 0 and acct["outstanding_ar"] > 0


def survivor_sort_key(acct, loc, bellhaven_id, contact_counts):
    """Rule 4: most expensive to lose comes first."""
    return (
        -(acct["lifetime_revenue"] + acct["outstanding_ar"]),            # 1. money
        -contact_counts.get(acct["account_id"], 0),                     # 2. related contacts
        acct["parent_id"] != bellhaven_id,                              # 3. already under Bellhaven
        acct["billing_street"].strip().lower() != loc["street"].lower(),  # 4. address matches site exactly
        acct["account_id"],                                             # 5. deterministic tiebreak
    )


# ---------- building proposals ----------

def add_note(old_note, text):
    """Append to the existing note; never wipe it."""
    line = f"[{TODAY} ownership sync] {text}"
    return f"{old_note}\n{line}" if old_note else line


def proposal_key(ptype, target, changes, create):
    """Stable id for a proposal. The note is left out because it contains today's date."""
    stable = {k: v for k, v in (changes or {}).items() if k != "note"}
    stable_create = {k: v for k, v in (create or {}).items() if k != "note"}
    raw = json.dumps([ptype, target, stable, stable_create], sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def make_proposal(ptype, title, acct=None, loc=None, changes=None, create=None,
                  move_contacts=None, score=None, reason="", sop=""):
    target = acct["account_id"] if acct else loc["slug"]
    return {
        "key": proposal_key(ptype, target, changes, create),
        "type": ptype,
        "title": title,
        "account_id": acct["account_id"] if acct else None,
        "slug": loc["slug"] if loc else None,
        "website": loc,
        "crm_before": acct,
        "changes": changes or {},
        "create": create,
        "move_contacts": move_contacts or [],
        "score": score,
        "reason": reason,
        "sop": sop,
    }


def desired_fields(loc, bellhaven_id):
    """What the CRM record should look like, according to the website."""
    return {
        "name": loc["name"],
        "billing_street": loc["street"],
        "billing_city": loc["city"],
        "billing_state": loc["state"],
        "billing_zip": loc["zip"],
        "care_type": CARE_MAP.get(loc["care_offerings"][0], loc["care_offerings"][0]),
        "parent_id": bellhaven_id,
    }


def field_diffs(acct, want):
    """Fields where the CRM disagrees with the website. Streets are compared normalized."""
    diffs = {}
    for field, value in want.items():
        current = acct[field] or ""
        if field == "billing_street":
            same = norm_street(current) == norm_street(value)
        elif field == "billing_city":
            same = clean(current) == clean(value)
        else:
            same = current == value
        if not same:
            diffs[field] = value
    return diffs


def new_account_body(loc, want, note):
    body = {k: v for k, v in want.items()}
    body.update({"phone": loc["phone"], "status": "Active", "note": note})
    return body


def build_proposals(locations, accounts, contacts):
    """Return (proposals, confident_matches). Pure function: no API calls."""
    by_id = {a["account_id"]: a for a in accounts}
    bellhaven_id = next(a["account_id"] for a in accounts if a["name"] == BELLHAVEN_PARENT_NAME)
    pool = candidate_accounts(accounts)
    contact_counts = {}
    for c in contacts:
        contact_counts[c["account_id"]] = contact_counts.get(c["account_id"], 0) + 1

    proposals, confident, matched_ids = [], [], set()

    for loc in locations:
        url = loc["source_url"]
        want = desired_fields(loc, bellhaven_id)
        scored = sorted(((score_pair(loc, a), a) for a in pool), key=lambda x: -x[0][0])
        matches = [(s, r, a) for (s, r), a in scored if s >= MATCH_SCORE]
        matched_ids.update(a["account_id"] for _, _, a in matches)

        # --- no CRM account: create one under Bellhaven ---
        if not matches:
            near = [f"{a['name']} ({a['account_id']}, {a['billing_street']}, {a['billing_city']}; score {s})"
                    for (s, _), a in scored if s >= REVIEW_SCORE
                    or (clean(a["billing_city"]) == clean(loc["city"])
                        and fuzz.token_set_ratio(norm_name(loc["name"]), norm_name(a["name"])) >= 60)]
            reason = "No CRM account shares this address."
            if near:
                reason += " Possible related account(s), address does not match, so not linked: " + "; ".join(near)
            note = f"Created from bellhaven website. Source: {url}"
            if near:
                note += ". Similar-named account with a different address exists: " + near[0]
            proposals.append(make_proposal(
                "CREATE", f"Create {loc['name']}", loc=loc,
                create=new_account_body(loc, want, add_note("", note)),
                score=scored[0][0][0] if scored else 0, reason=reason,
                sop="New account; no existing account to preserve."))
            continue

        # --- SOP: accounts with billing + AR under the wrong parent are never edited ---
        billing_olds = [m for m in matches if m[2]["parent_id"] != bellhaven_id and has_billing(m[2])]
        others = [m for m in matches if m not in billing_olds]

        if others:
            others.sort(key=lambda m: survivor_sort_key(m[2], loc, bellhaven_id, contact_counts))
            survivor_score, survivor_reason, survivor = others[0]
            losers = others[1:]
        else:
            survivor = None
            losers = []

        # Each billing account under the wrong parent: CHOW.
        for s, r, old in billing_olds:
            sop = (f"lifetime_revenue {old['lifetime_revenue']:,} > 0 and outstanding_ar "
                   f"{old['outstanding_ar']:,} > 0: old account is left as-is")
            if survivor:
                # An account for this facility already exists (or will after its own proposal): link to it.
                proposals.append(make_proposal(
                    "CHOW_EXISTING", f"CHOW link {old['name']} -> {survivor['name']}", acct=old, loc=loc,
                    changes={"chow_current_account": survivor["account_id"]}, score=s, reason=r,
                    sop=sop + f"; a current account for this facility already exists ({survivor['account_id']}), "
                              "so we link to it instead of creating a duplicate."))
            else:
                note = (f"Created by ownership sync as the current account for {loc['name']} after change of "
                        f"ownership. Previous account {old['account_id']} kept for billing. Source: {url}")
                proposals.append(make_proposal(
                    "CHOW", f"CHOW {old['name']}: new account under Bellhaven", acct=old, loc=loc,
                    changes={"chow_current_account": "<new account id>"},
                    create=new_account_body(loc, want, add_note("", note)), score=s, reason=r,
                    sop=sop + "; create a new account under Bellhaven, then set chow_current_account on the old one."))
                survivor = "CHOW"  # only one new account per facility

        # The survivor: re-parent and/or fix fields.
        if isinstance(survivor, dict):
            diffs = field_diffs(survivor, want)
            if not diffs:
                confident.append((loc, survivor, survivor_score, survivor_reason))
            else:
                ptype = "REPARENT" if "parent_id" in diffs else "UPDATE"
                what = ", ".join(f"{k}: '{survivor[k]}' -> '{v}'" for k, v in diffs.items() if k != "parent_id")
                text = ("Moved to Bellhaven parent (" + (survivor["parent_name"] or "no parent") + " before). "
                        if ptype == "REPARENT" else "") + (f"Updated to match website: {what}. " if what else "")
                if ptype == "REPARENT":
                    sop = ("No revenue history" if survivor["lifetime_revenue"] <= 0 else
                           f"No outstanding AR (revenue {survivor['lifetime_revenue']:,}, AR {survivor['outstanding_ar']:,})")
                    sop += ": re-parent the existing account directly."
                else:
                    sop = "Already under Bellhaven; no parent change, SOP not triggered."
                changes = dict(diffs, note=add_note(survivor["note"], text + f"Source: {url}"))
                proposals.append(make_proposal(ptype, f"{ptype.title()} {survivor['name']}", acct=survivor,
                                               loc=loc, changes=changes, score=survivor_score,
                                               reason=survivor_reason, sop=sop))

        # Losing duplicates.
        for s, r, loser in losers:
            text = (f"Duplicate of {survivor['account_id']} ({survivor['name']}), same address. "
                    f"Marked Inactive by ownership sync. Source: {url}")
            moving = [c["contact_id"] for c in contacts if c["account_id"] == loser["account_id"]]
            proposals.append(make_proposal(
                "DUPLICATE", f"Duplicate {loser['name']} -> {survivor['name']}", acct=loser, loc=loc,
                changes={"duplicate_of_account": survivor["account_id"], "status": "Inactive",
                         "note": add_note(loser["note"], text)},
                move_contacts=moving, score=s,
                reason=r + f". Survivor chosen by: revenue+AR, contacts, already under Bellhaven, "
                           "exact address, lowest id.",
                sop="Not moving to a new parent; SOP not triggered."))

    # --- Bellhaven accounts that no website location matched ---
    for acct in pool:
        if acct["parent_id"] != bellhaven_id or acct["account_id"] in matched_ids:
            continue
        same_address = [o for o in pool
                        if o["account_id"] != acct["account_id"] and o["parent_id"] != bellhaven_id
                        and street_number(o["billing_street"]) == street_number(acct["billing_street"]) != ""
                        and o["billing_zip"] == acct["billing_zip"]]
        if same_address:
            owner = same_address[0]
            owner_parent = by_id.get(owner["parent_id"], {}).get("name", "no parent")
            reason = (f"Not on bellhaven website. {owner['name']} ({owner['account_id']}) under {owner_parent} "
                      f"has the same address: looks like a change of ownership.")
            if has_billing(acct):
                proposals.append(make_proposal(
                    "CHOW_EXISTING", f"CHOW link {acct['name']} -> {owner['name']}", acct=acct,
                    changes={"chow_current_account": owner["account_id"]}, score=None, reason=reason,
                    sop=(f"lifetime_revenue {acct['lifetime_revenue']:,} > 0 and outstanding_ar "
                         f"{acct['outstanding_ar']:,} > 0: old account left as-is. The account under the new "
                         "parent already exists, so we link to it instead of creating a duplicate.")))
            else:
                proposals.append(make_proposal(
                    "DUPLICATE", f"Duplicate {acct['name']} -> {owner['name']}", acct=acct,
                    changes={"duplicate_of_account": owner["account_id"], "status": "Inactive",
                             "note": add_note(acct["note"], reason + " Marked duplicate by ownership sync.")},
                    move_contacts=[c["contact_id"] for c in contacts if c["account_id"] == acct["account_id"]],
                    reason=reason, sop="No revenue+AR; the new owner's account becomes the survivor."))
        elif acct["status"] != "Needs Review":
            proposals.append(make_proposal(
                "ORPHAN_REVIEW", f"Needs Review: {acct['name']}", acct=acct,
                changes={"status": "Needs Review",
                         "note": add_note(acct["note"], "Not on bellhaven website; no new owner found in CRM. "
                                                        "Flagged for review by ownership sync.")},
                reason="Under the Bellhaven parent but not on the website, and no other account shares its address.",
                sop="No parent change; SOP not triggered. Status only."))

    return proposals, confident
