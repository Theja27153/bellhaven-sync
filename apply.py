"""Write ONE approved proposal to the CRM. This is the only file that changes CRM data.

Safety checks before every write:
  - Already applied? Then do nothing and mark it approved.
  - Did someone change the account since the proposal was made? Then stop (no blind overwrites).
  - Re-parent: re-check the SOP on fresh data.
  - CHOW: create the new account, save its id right away, then link the old account.
    A retry reuses the saved id, so a second account is never created.
"""
import crm
import matcher
import store

# Fields that, if they changed since the proposal was made, mean we should stop and re-run the pipeline.
WATCHED = {"parent_id", "status", "lifetime_revenue", "outstanding_ar",
           "duplicate_of_account", "chow_current_account"}


class StaleProposal(Exception):
    pass


def _note_line(p):
    """The line this proposal adds to the note (proposal note = old note + our line)."""
    full, old = p["changes"].get("note", ""), (p["crm_before"] or {}).get("note", "")
    return full[len(old):].lstrip("\n") if full.startswith(old) else full


def _fresh_note(current_note, line):
    """Append our line to the note as it is NOW, so we never wipe text someone added meanwhile."""
    return f"{current_note}\n{line}" if current_note else line


def _already_applied(p, now):
    return all(now.get(k) == v for k, v in p["changes"].items() if k != "note")


def _check_unchanged(p, now):
    before = p["crm_before"]
    fields = (set(p["changes"]) - {"note"}) | WATCHED
    changed = [f for f in sorted(fields) if now.get(f) != before.get(f)]
    if changed:
        raise StaleProposal(f"Account changed since this proposal was made ({', '.join(changed)}). "
                            "Re-run the pipeline to get a fresh proposal.")


def _patch(p, now):
    fields = {k: v for k, v in p["changes"].items() if k != "note"}
    if "note" in p["changes"]:
        fields["note"] = _fresh_note(now["note"], _note_line(p))
    crm.update_account(p["account_id"], fields)
    return {"updated": p["account_id"], "fields": sorted(fields)}


def _create(body):
    resp = crm.create_account(body)
    new_id = resp.get("account_id") or (resp.get("data") or {}).get("account_id")
    if not new_id:
        raise RuntimeError(f"Create did not return an account_id: {resp}")
    return new_id


def _apply(p):
    ptype = p["type"]

    if ptype == "CREATE":
        # Someone may have created it since: look for an account at the same address under Bellhaven.
        body = p["create"]
        for a in crm.get_all_accounts():
            if (a["parent_id"] == body["parent_id"] and a["billing_zip"] == body["billing_zip"]
                    and matcher.street_number(a["billing_street"]) == matcher.street_number(body["billing_street"])):
                raise StaleProposal(f"An account already exists at this address: {a['account_id']} ({a['name']}).")
        return {"created": _create(body)}

    now = crm.get_account(p["account_id"])

    if ptype == "CHOW":
        new_id = store.saved_result(p["key"]).get("new_account_id")
        if not new_id:
            if now["chow_current_account"]:
                return {"note": "already linked", "chow_current_account": now["chow_current_account"]}
            _check_unchanged(p, now)
            if not matcher.has_billing(now):
                raise StaleProposal("Account no longer has revenue AND outstanding AR: the SOP now says re-parent. "
                                    "Re-run the pipeline.")
            new_id = _create(p["create"])
            # Save the new id BEFORE step 2. If step 2 fails, a retry reuses it.
            store.record(p["key"], "failed", {"new_account_id": new_id, "error": "step 2 (link) not done yet"})
        # Step 2: the ONLY change to the old account.
        crm.update_account(p["account_id"], {"chow_current_account": new_id})
        return {"new_account_id": new_id, "old_account_id": p["account_id"]}

    if _already_applied(p, now):
        return {"note": "already applied, nothing written"}
    _check_unchanged(p, now)

    if ptype == "REPARENT" and matcher.has_billing(now):
        raise StaleProposal("Account now has revenue AND outstanding AR: SOP requires a CHOW, not a re-parent.")
    if ptype == "CHOW_EXISTING":
        target = crm.get_account(p["changes"]["chow_current_account"])  # raises if it doesn't exist
        if target["duplicate_of_account"] or target["status"] == "Inactive":
            raise StaleProposal(f"Link target {target['account_id']} is inactive or a duplicate.")
        # SOP: chow_current_account is the only field we touch.
        crm.update_account(p["account_id"], {"chow_current_account": target["account_id"]})
        return {"updated": p["account_id"], "fields": ["chow_current_account"]}

    result = _patch(p, now)

    if ptype == "DUPLICATE" and p["move_contacts"]:
        survivor = p["changes"]["duplicate_of_account"]
        for cid in p["move_contacts"]:
            crm.update_contact(cid, {"account_id": survivor})
        result["moved_contacts"] = p["move_contacts"]
    return result


def approve(p):
    """Apply and record the decision. Returns (ok, result)."""
    try:
        result = _apply(p)
    except Exception as e:
        # Keep anything already saved (a CHOW's new account id), add the error. It stays in the queue.
        failed = store.saved_result(p["key"]) | {"error": str(e)}
        store.record(p["key"], "failed", failed)
        return False, failed
    store.record(p["key"], "approved", result)
    return True, result


def reject(p, reason=""):
    store.record(p["key"], "rejected", {"reason": reason})
