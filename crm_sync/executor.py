"""Writes an approved proposal to the CRM and reads it back to check."""

from collections.abc import Callable

from .crm import Crm
from .matcher import billing_hold
from .normalize import street_key, zip_key
from .proposals import NEW_ACCOUNT


class ApplyError(RuntimeError):
    pass


def apply(item: dict, crm: Crm, save_progress: Callable[[dict], None]) -> dict:
    progress = {"written": [], "new_account_id": None, **item["progress"]}
    remaining = item["writes"][len(progress["written"]):]

    _check_requirement(item["requires"], crm)
    live = {w["account_id"]: _check_unchanged(w, crm) for w in remaining if w["action"] == "update"}

    for write in remaining:
        fields = {f: progress["new_account_id"] if v == NEW_ACCOUNT else v for f, v in write["fields"].items()}
        if write["action"] == "create":
            account_id = _existing_account(fields, item["writes"], crm)
            if not account_id:
                account_id = crm.create_account({**fields, "note": write["note"]})
            progress["new_account_id"] = account_id
        else:
            account_id = write["account_id"]
            crm.update_account(account_id, _with_note(fields, write["note"], live[account_id]["note"]))

        stored = _verify(crm, account_id, fields)
        progress["written"].append({
            "action": write["action"],
            "account_id": account_id,
            "name": stored["name"],
            "fields": {f: stored[f] for f in fields},
            "note": stored["note"],
        })
        save_progress(progress)
    return progress


def _check_requirement(requires: dict | None, crm: Crm) -> None:
    if not requires:
        return
    account = crm.account(requires["account_id"])
    if account["parent_id"] != requires["parent_id"]:
        raise ApplyError(
            f"'{account['name']}' is not under {requires['parent']} yet. Approve that ownership change first, then this one."
        )
    if account["status"] != "Active" or account["duplicate_of_account"]:
        raise ApplyError(f"'{account['name']}' is no longer an active account, so nothing should point to it.")


def _check_unchanged(write: dict, crm: Crm) -> dict:
    account = crm.account(write["account_id"])
    moved = [
        field for field, seen in write["expected"].items()
        if account[field] != seen and account[field] != write["fields"].get(field)
    ]
    if moved:
        raise ApplyError(
            f"{account['name']} changed in the CRM since this was proposed ({', '.join(moved)}). Nothing was written. Run the check again for an updated proposal."
        )
    # check the SOP again on live data, AR may have changed since the run
    if write["fields"].get("parent_id", account["parent_id"]) != account["parent_id"] and billing_hold(account):
        raise ApplyError(f"{account['name']} has open AR, so its parent must not change. Nothing was written.")
    return account


def _existing_account(fields: dict, writes: list[dict], crm: Crm) -> str | None:
    # The API has no delete, so make sure an earlier attempt did not already create it.
    expected = {w["account_id"] for w in writes}
    for account in crm.accounts(zip=fields["billing_zip"]):
        if account["duplicate_of_account"] or account["chow_current_account"] or account["account_id"] in expected:
            continue
        if street_key(account["billing_street"]) != street_key(fields["billing_street"]):
            continue
        if zip_key(account["billing_zip"]) != zip_key(fields["billing_zip"]):
            continue
        if account["parent_id"] == fields["parent_id"] and account["name"] == fields["name"]:
            return account["account_id"]
        raise ApplyError(
            f"'{account['name']}' now exists at this address. Nothing was written. Run the check again for an updated proposal."
        )
    return None


def _with_note(fields: dict, note: str, current: str) -> dict:
    if not note or note in current:
        return fields
    return {**fields, "note": f"{current}\n{note}" if current else note}


def _verify(crm: Crm, account_id: str, fields: dict) -> dict:
    stored = crm.account(account_id)
    wrong = [f for f, v in fields.items() if stored.get(f) != v]
    if wrong:
        raise ApplyError(f"The CRM accepted the write to {account_id} but did not store: {', '.join(wrong)}.")
    return stored
