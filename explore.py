"""One-off look at the data before we build matching: parents, counts, and the scraped site."""
import json
from collections import Counter
from pathlib import Path

import crm
import scraper

accounts = crm.get_all_accounts()
Path("data").mkdir(exist_ok=True)
Path("data/crm_snapshot.json").write_text(json.dumps(accounts, indent=2))
print(f"CRM accounts: {len(accounts)}\n")

parents = [a for a in accounts if "(Parent Account)" in a["name"]]
print("Parent accounts:")
for p in parents:
    print(f"  {p['account_id']}  {p['name']}")

print("\nAccounts per parent:")
for name, n in Counter(a["parent_name"] or "(no parent)" for a in accounts).most_common():
    print(f"  {n:4}  {name}")

print("\nStatus:", dict(Counter(a["status"] for a in accounts)))
print("Care types:", dict(Counter(a["care_type"] for a in accounts)))
print("With revenue AND AR:", sum(1 for a in accounts if a["lifetime_revenue"] > 0 and a["outstanding_ar"] > 0))
print("Already flagged duplicate:", sum(1 for a in accounts if a["duplicate_of_account"]))

locs = scraper.scrape()
print(f"\nWebsite communities: {len(locs)}")
print("Care offerings:", dict(Counter(c for l in locs for c in l["care_offerings"])))
for l in locs:
    print(f"  {l['name']:<50} {l['street']:<28} {l['city']}, {l['state']} {l['zip']}  {l['care_offerings']}")
