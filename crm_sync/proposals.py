import hashlib
import json
from dataclasses import asdict, dataclass, field

# placeholder for the id of an account created earlier in the same proposal
NEW_ACCOUNT = "$new_account"

# if any of these changed in the CRM since the run, the proposal is stale
GUARDED_FIELDS = (
    "name", "parent_id", "billing_street", "billing_city", "billing_state", "billing_zip",
    "status", "lifetime_revenue", "outstanding_ar", "chow_current_account", "duplicate_of_account",
)

_INCIDENTAL = ("phone", "care_type")


@dataclass
class Write:
    action: str  # "create" or "update"
    fields: dict
    account_id: str = ""
    note: str = ""
    expected: dict = field(default_factory=dict)


@dataclass
class Proposal:
    kind: str
    subject: str  # account_id, or the website slug when no account exists yet
    title: str
    tag: str  # short text for the queue
    summary: str
    caution: str  # set when the match is weak
    writes: list[Write]
    changes: list[dict]  # before/after
    comparison: dict  # side by side table
    reasons: list[str]
    ruled_out: list[dict] = field(default_factory=list)
    sop: dict | None = None
    requires: dict | None = None  # account that must be under the right parent first

    @property
    def key(self) -> str:
        # Must be the same on every run so decided items are not proposed again.
        # Notes have the date in them, and phone/care type can change on the site.
        identity = [self.subject]
        for write in self.writes:
            skip = _INCIDENTAL if write.action == "create" else ()
            identity.append([write.action, write.account_id, {f: v for f, v in write.fields.items() if f not in skip}])
        return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:16]

    def as_dict(self) -> dict:
        return {"key": self.key, **asdict(self)}
