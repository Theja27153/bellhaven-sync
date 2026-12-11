"""Daily job: scrape the website, compare with the CRM, queue new proposals.

This never writes to the CRM. Changes only happen when a reviewer approves them in app.py.

    python run_pipeline.py          # scrape + match + queue
    python run_pipeline.py --list   # also print every pending proposal
"""
import sys
from collections import Counter

import crm
import matcher
import scraper
import store


def main():
    locations = scraper.scrape()
    accounts = crm.get_all_accounts()
    contacts = crm.get_all_contacts()
    proposals, confident = matcher.build_proposals(locations, accounts, contacts)
    new = store.add_proposals(proposals)

    print(f"Website locations: {len(locations)}   CRM accounts: {len(accounts)}")
    print(f"Confident matches (no change needed): {len(confident)}")
    print(f"Proposals found this run: {len(proposals)}  {dict(Counter(p['type'] for p in proposals))}")
    print(f"New proposals queued: {new}")
    print(f"Queue: {store.counts()}")

    if "--list" in sys.argv:
        for p in store.pending():
            changes = {k: v for k, v in p["changes"].items() if k != "note"}
            print(f"\n[{p['type']}] {p['title']}  (score {p['score']})")
            if changes:
                print(f"   changes: {changes}")
            if p["create"]:
                print(f"   create:  {p['create']['name']}, {p['create']['billing_street']}, "
                      f"{p['create']['billing_city']} -> parent {p['create']['parent_id']}")
            print(f"   reason:  {p['reason']}")
            print(f"   SOP:     {p['sop']}")


if __name__ == "__main__":
    main()
