"""Match website locations to CRM accounts and build the proposals.

Matching is on address. Names change too often and some are shared by
different facilities, so name is only a fallback when there is no street.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from .normalize import crm_care_types, is_po_box, name_key, phone_key, street_key, text_key, zip_key
from .proposals import GUARDED_FIELDS, NEW_ACCOUNT, Proposal, Write
from .scraper import Location, Site

PARENT_SUFFIX = "(Parent Account)"
_GENERIC_OPERATOR_WORDS = {"senior", "living", "communities", "care", "group", "healthcare", "health", "partners", "eldercare"}

FIELD_LABELS = {
    "name": "Name",
    "parent_id": "Parent company",
    "billing_street": "Street",
    "billing_city": "City",
    "billing_state": "State",
    "billing_zip": "ZIP",
    "care_type": "Care type",
    "phone": "Phone",
    "status": "Status",
    "chow_current_account": "CHOW: current account",
    "duplicate_of_account": "Duplicate of",
}


@dataclass
class Reconciliation:
    proposals: list[Proposal]
    locations: list[dict]  # one row per website location


def billing_hold(account: dict) -> bool:
    # SOP: has revenue and open AR, so the parent must not change
    return account["lifetime_revenue"] > 0 and account["outstanding_ar"] > 0


def operator_name(parent_name: str) -> str:
    return parent_name.replace(PARENT_SUFFIX, "").strip()


def reconcile(
    site: Site,
    accounts: list[dict],
    contacts: list[dict],
    operator: str,
    today: date,
    rejected: frozenset[tuple[str, str, str]] = frozenset(),
) -> Reconciliation:
    return _Reconciler(site, accounts, contacts, operator, today, rejected).run()


class _Reconciler:
    def __init__(self, site, accounts, contacts, operator, today, rejected):
        self.site = site
        self.today = today.isoformat()
        self.rejected = rejected
        self.by_id = {a["account_id"]: a for a in accounts}

        parents = [a for a in accounts if a["name"] == f"{operator} {PARENT_SUFFIX}"]
        if len(parents) != 1:
            raise ValueError(f"Expected one parent account for {operator}, found {len(parents)}")
        self.parent = parents[0]
        self.operator = operator

        parent_ids = {a["parent_id"] for a in accounts if a["parent_id"]}
        self.facilities = [
            a for a in accounts
            if a["account_id"] not in parent_ids and not a["name"].endswith(PARENT_SUFFIX)
        ]
        # skip accounts already closed as a duplicate or linked to a new owner
        self.open = [a for a in self.facilities if not a["duplicate_of_account"] and not a["chow_current_account"]]

        self.contacts = defaultdict(list)
        for contact in contacts:
            if contact["is_active"]:
                self.contacts[contact["account_id"]].append(contact)

        self.proposals: list[Proposal] = []
        self.rows: list[dict] = []

    def run(self) -> Reconciliation:
        matched: set[str] = set()
        for location in self.site.locations:
            matched |= self._reconcile_location(location)
        for account in self.open:
            if self._is_ours(account) and account["account_id"] not in matched:
                self._reconcile_unlisted(account)
        return Reconciliation(self.proposals, self.rows)

    def _reconcile_location(self, location: Location) -> set[str]:
        candidates = [a for a in self.open if self._same_facility(location, a)]
        before = len(self.proposals)

        if not candidates:
            outcome, keep = "No CRM account", None
            self._propose_create(location)
        else:
            keep, *others = sorted(candidates, key=lambda a: self._rank(location, a), reverse=True)
            if billing_hold(keep) and not self._is_ours(keep):
                outcome = "Change of ownership"
                self._propose_chow(location, candidates)
            else:
                outcome = self._propose_fix(location, keep) or "Match"
                for other in others:
                    self._propose_extra(location, other, keep)

        self.rows.append({
            "location": location.as_dict(),
            "outcome": outcome,
            "account": self._brief(keep) if keep else None,
            "extra_accounts": len(candidates) - 1 if len(candidates) > 1 else 0,
            "proposals": [p.key for p in self.proposals[before:]],
        })
        return {a["account_id"] for a in candidates}

    def _same_facility(self, location: Location, account: dict) -> bool:
        same_town = (text_key(account["billing_city"]), account["billing_state"]) == (text_key(location.city), location.state)
        same_zip = zip_key(account["billing_zip"]) == location.zip
        if street_key(account["billing_street"]) == street_key(location.street) and (same_town or same_zip):
            return True
        no_street = is_po_box(account["billing_street"]) or not account["billing_street"].strip()
        return no_street and same_town and name_key(account["name"]) == name_key(location.name)

    def _rank(self, location: Location, account: dict) -> tuple:
        # picks which account to keep when a building has more than one, most important first
        return (
            self._is_ours(account),
            not billing_hold(account),
            account["status"] == "Active",
            account["lifetime_revenue"] > 0,
            self._same_phone(location, account),
            self._has_administrator(location, account),
            name_key(account["name"]) == name_key(location.name),
            len(self.contacts[account["account_id"]]),
            self._joined_operator(account),
            text_key(account["billing_street"]) == text_key(location.street),
            account["account_id"],
        )

    # same order as _rank
    _RANK_REASONS = (
        "it already sits under the right parent",
        "it has no open billing balance",
        "it is the active one",
        "it carries the revenue history",
        "its phone number matches the website",
        "its administrator matches the website",
        "its name matches the website",
        "it has more contacts attached",
        "its current parent is named on the website as having joined Bellhaven",
        "its street is written exactly as on the website",
        "nothing else separates the two, so the choice is arbitrary",
    )

    def _why_kept(self, location: Location, keep: dict, other: dict, other_label: str = "this one") -> str:
        pairs = zip(self._rank(location, keep), self._rank(location, other), strict=True)
        decisive = next(i for i, (a, b) in enumerate(pairs) if a != b)
        return f"Kept '{keep['name']}' over {other_label} because {self._RANK_REASONS[decisive]}."

    def _propose_create(self, location: Location) -> None:
        ruled_out = self._near_misses(location)
        reasons = [
            f"No CRM account has this street address, and none in {location.city}, {location.state} has this name.",
            self._listing_reason(location),
        ]
        self._add(
            kind="create",
            subject=location.slug,
            title=location.name,
            tag=f"{location.city}, {location.state}",
            summary=f"On the website with no CRM account. Create it under {self.operator}.",
            caution="A similar account exists. Make sure it really is a different facility." if ruled_out else "",
            writes=[self._create_write(location, f"Added from the {self.operator} website: {location.url}")],
            changes=self._create_rows(location),
            comparison=self._compare(
                [("Website", self._site_view(location))]
                + [("Ruled out", self._crm_view(self.by_id[other["account_id"]])) for other in ruled_out]
            ),
            reasons=reasons,
            ruled_out=ruled_out,
        )

    def _propose_fix(self, location: Location, account: dict) -> str | None:
        fields = self._differences(location, account)
        if not fields:
            return None

        moved, renamed = "parent_id" in fields, "name" in fields
        rebranded = renamed and name_key(account["name"]) != name_key(location.name)
        corrected = [f for f in fields if f not in ("parent_id", "name")]
        old_operator = operator_name(account["parent_name"]) or "no parent"

        actions, notes = [], []
        if moved:
            actions.append(f"move from {old_operator} to {self.operator}")
            notes.append(f"Parent changed from {old_operator} to {self.operator}: the facility is listed on {location.url}.")
        if renamed:
            actions.append("update the old name" if rebranded else "match the website's spelling of the name")
            if rebranded:
                notes.append(f"Formerly '{account['name']}'.")
        if corrected:
            actions.append("correct the " + ", ".join(FIELD_LABELS[f].lower() if f != "billing_zip" else "ZIP" for f in corrected))

        self._add(
            kind="reparent" if moved else "update",
            subject=account["account_id"],
            title=location.name,
            tag=f"From {old_operator}" if moved else ", ".join(FIELD_LABELS[f] for f in fields),
            summary=_sentence(actions),
            caution=self._caution(location, account),
            writes=[self._update_write(account, fields, " ".join(notes))],
            changes=self._change_rows(account, fields),
            comparison=self._compare([("Website", self._site_view(location)), ("CRM account", self._crm_view(account))]),
            reasons=self._match_reasons(location, account),
            ruled_out=self._near_misses(location),
            sop=self._sop(account, "Re-parent the existing account directly.") if moved else None,
        )
        return "Wrong parent" if moved else "Outdated details"

    def _propose_chow(self, location: Location, old_accounts: list[dict]) -> None:
        old = old_accounts[0]
        old_operator = operator_name(old["parent_name"]) or "no parent"
        note = (
            f"Change of ownership: {old_operator} to {self.operator}. "
            f"Earlier account {', '.join(a['account_id'] for a in old_accounts)} is kept as is for billing."
        )
        writes = [self._create_write(location, note)]
        writes += [self._update_write(a, {"chow_current_account": NEW_ACCOUNT}) for a in old_accounts]
        changes = self._create_rows(location)
        for account in old_accounts:
            changes += self._change_rows(account, {"chow_current_account": NEW_ACCOUNT})

        self._add(
            kind="chow_create",
            subject=old["account_id"],
            title=location.name,
            tag=f"From {old_operator}, open AR",
            summary=f"Moved from {old_operator} with open AR. Create a new account and link the old one to it.",
            caution=self._caution(location, old),
            writes=writes,
            changes=changes,
            comparison=self._compare(
                [("Website", self._site_view(location))] + [("Old CRM account", self._crm_view(a)) for a in old_accounts]
            ),
            reasons=self._match_reasons(location, old),
            sop=self._sop(old, "Keep the old account unchanged, create a new one, and link old to new."),
        )

    def _propose_extra(self, location: Location, other: dict, keep: dict) -> None:
        if billing_hold(other):
            if not self._is_ours(other):
                self._propose_chow_link(other, keep, self.parent, location)
            else:
                self._propose_review(
                    other,
                    f"Looks like a duplicate of {keep['name']} ({keep['account_id']}) but has open AR. Billing should settle it first.",
                    [self._why_kept(location, keep, other)],
                )
            return

        self._propose_duplicate(
            other, keep, self.parent,
            reasons=[
                f"Both accounts are at {location.street}, {location.city}, {location.state}. The website lists one community there.",
                self._why_kept(location, keep, other),
                *self._joined_reason(other),
                *self._stranded_contacts(other, keep),
            ],
            caution="" if self._is_ours(other) or self._joined_operator(other) else "Only the address links this account to the one being kept.",
            columns=[("Website", self._site_view(location)), ("This account", self._crm_view(other)), ("Account to keep", self._crm_view(keep))],
        )

    def _reconcile_unlisted(self, account: dict) -> None:
        successors = [
            a for a in self.open
            if a["parent_id"] and not self._is_ours(a) and a["status"] == "Active"
            and street_key(a["billing_street"]) == street_key(account["billing_street"])
            and zip_key(a["billing_zip"]) == zip_key(account["billing_zip"])
        ]
        if successors:
            successor = min(successors, key=lambda a: a["account_id"])
            if billing_hold(account):
                self._propose_chow_link(account, successor, self.by_id[successor["parent_id"]])
            else:
                self._propose_duplicate(
                    account, successor, self.by_id[successor["parent_id"]],
                    reasons=[
                        self._gone_reason(),
                        self._successor_reason(successor, operator_name(successor["parent_name"])),
                        *self._stranded_contacts(account, successor),
                    ],
                    caution="",
                    columns=[("This account", self._crm_view(account)), ("Account to keep", self._crm_view(successor))],
                )
        elif account["status"] == "Active":
            self._propose_review(
                account,
                f"Not on the {self.operator} website. Possibly sold or closed: confirm the current owner.",
                [
                    self._gone_reason(),
                    "No other CRM account is at this address, so there is no sign of who runs it now.",
                    "The parent stays as is until someone confirms the new owner. Dropping off a website is not proof of a closure.",
                ],
            )

    def _propose_chow_link(self, old: dict, current: dict, owner: dict, location: Location | None = None) -> None:
        fields = {"chow_current_account": current["account_id"]}
        new_operator = operator_name(owner["name"])
        columns = [("Old account", self._crm_view(old)), ("Current account", self._crm_view(current))]
        self._add(
            kind="chow_link",
            subject=old["account_id"],
            title=old["name"],
            tag=f"Now {new_operator}, open AR",
            summary=f"Now run by {new_operator}, which already has an account here. Link the old account to it.",
            caution="",
            writes=[self._update_write(old, fields)],
            changes=self._change_rows(old, fields),
            comparison=self._compare(([("Website", self._site_view(location))] if location else []) + columns),
            reasons=([] if location else [self._gone_reason()]) + [self._successor_reason(current, new_operator)],
            sop=self._sop(old, "Keep the old account unchanged and link it. The new owner's account already exists, so none is created."),
            requires=self._requires(current, owner),
        )

    def _propose_duplicate(
        self, loser: dict, keep: dict, owner: dict, reasons: list[str], caution: str, columns: list
    ) -> None:
        fields = {"duplicate_of_account": keep["account_id"], "status": "Inactive"}
        note = f"Duplicate of {keep['account_id']}: same facility at the same address."
        self._add(
            kind="duplicate",
            subject=loser["account_id"],
            title=loser["name"],
            tag=f"Keep {keep['name']}",
            summary=f"Second account for the same building. Mark it Inactive and point it to '{keep['name']}'.",
            caution=caution,
            writes=[self._update_write(loser, fields, note)],
            changes=self._change_rows(loser, fields),
            comparison=self._compare(columns),
            reasons=reasons,
            requires=self._requires(keep, owner),
        )

    def _propose_review(self, account: dict, note: str, reasons: list[str]) -> None:
        fields = {"status": "Needs Review"}
        self._add(
            kind="needs_review",
            subject=account["account_id"],
            title=account["name"],
            tag=f"{account['billing_city']}, {account['billing_state']}",
            summary=note,
            caution="This only flags the account. Someone still has to find out what happened.",
            writes=[self._update_write(account, fields, note)],
            changes=self._change_rows(account, fields),
            comparison=self._compare([("CRM account", self._crm_view(account))]),
            reasons=reasons,
        )

    def _add(self, **kwargs) -> None:
        self.proposals.append(Proposal(**kwargs))

    def _differences(self, location: Location, account: dict) -> dict:
        fields = {}
        if not self._is_ours(account):
            fields["parent_id"] = self.parent["account_id"]
        if account["name"] != location.name:
            fields["name"] = location.name
        if street_key(account["billing_street"]) != street_key(location.street):
            fields["billing_street"] = location.street
        if text_key(account["billing_city"]) != text_key(location.city):
            fields["billing_city"] = location.city
        if account["billing_state"] != location.state:
            fields["billing_state"] = location.state
        if zip_key(account["billing_zip"]) != location.zip:
            fields["billing_zip"] = location.zip
        care = crm_care_types(location.care_offerings)
        if account["care_type"] not in care:
            fields["care_type"] = care[0]
        if account["status"] == "Inactive":
            fields["status"] = "Active"
        return {f: v for f, v in fields.items() if (account["account_id"], f, v) not in self.rejected}

    def _create_write(self, location: Location, note: str) -> Write:
        return Write("create", self._new_account(location), note=f"{self.today}: {note}")

    def _update_write(self, account: dict, fields: dict, note: str = "") -> Write:
        return Write(
            "update", fields, account["account_id"],
            note=f"{self.today}: {note}" if note else "",
            expected={f: account[f] for f in GUARDED_FIELDS},
        )

    def _new_account(self, location: Location) -> dict:
        return {
            "name": location.name,
            "parent_id": self.parent["account_id"],
            "billing_street": location.street,
            "billing_city": location.city,
            "billing_state": location.state,
            "billing_zip": location.zip,
            "care_type": crm_care_types(location.care_offerings)[0],
            "phone": location.phone,
            "status": "Active",
        }

    def _is_ours(self, account: dict) -> bool:
        return account["parent_id"] == self.parent["account_id"]

    def _same_phone(self, location: Location, account: dict) -> bool:
        return bool(location.phone) and phone_key(location.phone) == phone_key(account["phone"])

    def _has_administrator(self, location: Location, account: dict) -> bool:
        return any(text_key(c["name"]) == text_key(location.administrator) for c in self.contacts[account["account_id"]])

    def _joined_operator(self, account: dict) -> bool:
        return bool(self._joined_reason(account))

    def _joined_reason(self, account: dict) -> list[str]:
        # the About page names the groups Bellhaven took over
        owner = operator_name(account["parent_name"])
        brand = " ".join(w for w in owner.split() if w.lower() not in _GENERIC_OPERATOR_WORDS)
        if not brand or self._is_ours(account):
            return []
        sentence = next((s for s in self.site.about_text.split(". ") if brand.lower() in s.lower()), None)
        return [f"{self.operator}'s About page mentions {brand}: '{sentence.strip().rstrip('.')}.'"] if sentence else []

    def _caution(self, location: Location, account: dict) -> str:
        # address alone is not enough, want at least one more thing to match
        score = (
            2 * (street_key(account["billing_street"]) == street_key(location.street))
            + (name_key(account["name"]) == name_key(location.name))
            + self._same_phone(location, account)
            + self._has_administrator(location, account)
            + self._is_ours(account)
        )
        return "" if score >= 3 else "Little besides the address links this account to the website."

    def _match_reasons(self, location: Location, account: dict) -> list[str]:
        reasons = []
        if street_key(account["billing_street"]) == street_key(location.street):
            reasons.append("Same street address as the website.")
        else:
            reasons.append(f"The CRM has '{account['billing_street']}' instead of a street, so this was matched on name and town.")
        if self._same_phone(location, account):
            reasons.append("Same phone number as the website.")
        if self._has_administrator(location, account):
            reasons.append(f"{location.administrator} is the administrator on the website and a contact on this account.")
        reasons += self._joined_reason(account)
        others = [a for a in self.open if a is not account and self._same_facility(location, a)]
        for other in others:
            reasons.append(self._why_kept(location, account, other, f"'{other['name']}'"))
        if not location.in_directory:
            reasons.append(self._listing_reason(location))
        return reasons

    def _listing_reason(self, location: Location) -> str:
        if location.in_directory:
            return f"Listed in the website's community directory: {location.url}"
        return f"Announced on the website's home page but missing from its directory: {location.url}"

    def _gone_reason(self) -> str:
        return f"Not among the {len(self.site.locations)} communities on the {self.operator} website."

    def _successor_reason(self, account: dict, owner_name: str) -> str:
        return f"'{account['name']}' is an active account at the same address under {owner_name}."

    def _stranded_contacts(self, loser: dict, keep: dict) -> list[str]:
        people = [f"{c['name']} ({c['title']})" for c in self.contacts[loser["account_id"]]]
        return [f"Contacts on this account are not moved: {', '.join(people)}. Add them to '{keep['name']}' if still current."] if people else []

    def _near_misses(self, location: Location) -> list[dict]:
        # same name or same town, but a different facility. Shown to the reviewer.
        found = []
        for account in self.open:
            if self._same_facility(location, account):
                continue
            same_name = name_key(account["name"]) == name_key(location.name)
            same_town = (text_key(account["billing_city"]), account["billing_state"]) == (text_key(location.city), location.state)
            if not (same_name or same_town):
                continue
            town = f"{account['billing_city']}, {account['billing_state']}"
            why = f"Different street: {account['billing_street']}." if same_town else f"Same name, but in {town}."
            if not self._same_phone(location, account) and not self._has_administrator(location, account):
                why += " Phone and administrator differ too."
            found.append({**self._brief(account), "why": why})
        return found

    def _sop(self, account: dict, action: str) -> dict:
        return {
            "lifetime_revenue": account["lifetime_revenue"],
            "outstanding_ar": account["outstanding_ar"],
            "hold": billing_hold(account),
            "action": action,
        }

    def _requires(self, account: dict, owner: dict) -> dict:
        return {"account_id": account["account_id"], "name": account["name"],
                "parent_id": owner["account_id"], "parent": operator_name(owner["name"])}

    def _brief(self, account: dict) -> dict:
        return {
            "account_id": account["account_id"],
            "name": account["name"],
            "parent": operator_name(account["parent_name"]) or "No parent",
        }

    def _display(self, field: str, value: str) -> str:
        if value == NEW_ACCOUNT:
            return "The new account above"
        if field == "parent_id":
            return operator_name(self.by_id[value]["name"]) if value else "No parent"
        if field in ("chow_current_account", "duplicate_of_account") and value:
            return f"{self.by_id[value]['name']} ({value})"
        return value or "Empty"

    def _change_rows(self, account: dict, fields: dict) -> list[dict]:
        return [
            {
                "target": f"{account['name']} ({account['account_id']})",
                "label": FIELD_LABELS[f],
                "before": self._display(f, account[f]),
                "after": self._display(f, v),
            }
            for f, v in fields.items()
        ]

    def _create_rows(self, location: Location) -> list[dict]:
        address = f"{location.street}, {location.city}, {location.state} {location.zip}"
        shown = {FIELD_LABELS[f]: self._display(f, v) for f, v in self._new_account(location).items() if not f.startswith("billing_")}
        return [
            {"target": "New account", "label": label, "before": None, "after": value}
            for label, value in {"Name": shown.pop("Name"), "Address": address, **shown}.items()
        ]

    def _site_view(self, location: Location) -> dict:
        return {
            "Name": (location.name, name_key(location.name)),
            "Street": (location.street, street_key(location.street)),
            "City": (f"{location.city}, {location.state}", text_key(f"{location.city} {location.state}")),
            "ZIP": (location.zip, location.zip),
            "Care": (", ".join(location.care_offerings), frozenset(crm_care_types(location.care_offerings))),
            "Phone": (location.phone, phone_key(location.phone)),
            "Contacts": (f"{location.administrator} (Administrator)", frozenset({text_key(location.administrator)})),
        }

    def _crm_view(self, account: dict) -> dict:
        people = self.contacts[account["account_id"]]
        return {
            "Name": (account["name"], name_key(account["name"])),
            "Street": (account["billing_street"], street_key(account["billing_street"])),
            "City": (f"{account['billing_city']}, {account['billing_state']}", text_key(f"{account['billing_city']} {account['billing_state']}")),
            "ZIP": (account["billing_zip"], zip_key(account["billing_zip"])),
            "Care": (account["care_type"], frozenset({account["care_type"]})),
            "Phone": (account["phone"], phone_key(account["phone"])),
            "Contacts": (", ".join(f"{c['name']} ({c['title']})" for c in people) or "None", frozenset(text_key(c["name"]) for c in people)),
            "Parent": (operator_name(account["parent_name"]) or "No parent", None),
            "Status": (account["status"], None),
            "Revenue": (f"${account['lifetime_revenue']:,}", None),
            "Open AR": (f"${account['outstanding_ar']:,}", None),
            "Account ID": (account["account_id"], None),
        }

    @staticmethod
    def _compare(columns: list[tuple[str, dict]]) -> dict:
        first = columns[0][1]
        labels = list(dict.fromkeys(label for _, view in columns for label in view))
        rows = []
        for label in labels:
            cells = []
            for index, (_, view) in enumerate(columns):
                text, key = view.get(label, ("", None))
                _, reference = first.get(label, ("", None))
                agrees = None
                if index and key and reference:
                    agrees = bool(key & reference) if label in ("Care", "Contacts") else key == reference
                cells.append({"text": text, "agrees": agrees})
            rows.append({"label": label, "cells": cells})
        return {"columns": [title for title, _ in columns], "rows": rows}


def _sentence(actions: list[str]) -> str:
    joined = actions[0] if len(actions) == 1 else ", ".join(actions[:-1]) + " and " + actions[-1]
    return joined[0].upper() + joined[1:] + "."
