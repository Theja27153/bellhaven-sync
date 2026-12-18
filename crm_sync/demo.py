"""Build the public, synthetic-only demo dataset using the real matcher."""

import json
from datetime import date
from pathlib import Path

from .matcher import PARENT_SUFFIX, reconcile
from .scraper import Location, Site

OPERATOR = "Bellhaven Demo"
PARENT = "DEMO-PARENT"
FORMER = "DEMO-FORMER"


def location(slug: str, name: str, street: str, *, city: str = "Example Springs") -> Location:
    return Location(slug, f"https://operator.example/communities/{slug}", name, street,
                    city, "OH", "00000", ("Assisted Living",), "Demo administrator", "(202) 555-0100", True)


def account(account_id: str, name: str, *, street: str = "", parent: str = "",
            revenue: int = 0, open_ar: int = 0) -> dict:
    return {
        "account_id": account_id, "name": name, "parent_id": parent,
        "parent_name": {PARENT: f"{OPERATOR} {PARENT_SUFFIX}", FORMER: f"Example Former Operator {PARENT_SUFFIX}"}.get(parent, ""),
        "billing_street": street, "billing_city": "Example Springs", "billing_state": "OH", "billing_zip": "00000",
        "care_type": "Assisted Living", "phone": "(202) 555-0100", "status": "Active",
        "lifetime_revenue": revenue, "outstanding_ar": open_ar,
        "duplicate_of_account": "", "chow_current_account": "", "note": "",
    }


def build_demo() -> dict:
    site = Site(tuple([
        location("maple", "Demo Maple House", "101 Example Avenue"),
        location("cedar", "Demo Cedar House", "202 Example Avenue"),
        location("willow", "Demo Willow House", "303 Example Avenue"),
        location("juniper", "Demo Juniper House", "404 Example Avenue"),
        location("birch", "Demo Birch House", "505 Example Avenue"),
    ]), "Synthetic operator description.")
    rows = [
        account(PARENT, f"{OPERATOR} {PARENT_SUFFIX}"),
        account(FORMER, f"Example Former Operator {PARENT_SUFFIX}"),
        account("DEMO-101", "Demo Maple House", street="101 Example Ave", parent=PARENT),
        account("DEMO-202", "Demo Cedar House", street="202 Example Ave", parent=FORMER, revenue=12000),
        account("DEMO-303", "Demo Willow House", street="303 Example Avenue", parent=FORMER, revenue=24000, open_ar=1800),
        account("DEMO-404", "Demo Juniper House", street="404 Example Avenue", parent=PARENT),
        account("DEMO-405", "Demo Juniper House Copy", street="404 Example Ave", parent=FORMER),
        account("DEMO-606", "Demo Legacy House", street="606 Example Avenue", parent=PARENT),
    ]
    result = reconcile(site, rows, [], OPERATOR, date(2026, 1, 1))
    return {"schema": 1, "synthetic": True, "locations": result.locations,
            "proposals": [proposal.as_dict() for proposal in result.proposals]}


def main() -> None:
    output = Path(__file__).resolve().parent.parent / "demo" / "data.json"
    output.write_text(json.dumps(build_demo(), indent=2) + "\n")
    print(f"Generated {output}")


if __name__ == "__main__":
    main()
